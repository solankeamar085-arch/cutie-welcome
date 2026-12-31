import asyncio
import logging
import random
import re
import time
from typing import Optional

import aiohttp
import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from config import DATA_DIR
from success_messages import animate_interaction_success, animate_prefix_success

log = logging.getLogger("cutie.pokemon")
DB_PATH = DATA_DIR / "cutie.sqlite3"
POKE_API = "https://pokeapi.co/api/v2/pokemon/{pokemon_id}"
ANIMATED_SPRITE = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/versions/generation-v/black-white/animated/{pokemon_id}.gif"
STATIC_SPRITE = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/{pokemon_id}.png"
DEFAULT_SPAWN_INTERVAL = 2 * 60 * 60
DEFAULT_DESPAWN_SECONDS = 2 * 60 * 60
STARTER_CHOICES = {"bulbasaur": 1, "charmander": 4, "squirtle": 7}
REGION_STARTERS = {
    "Kanto": (("Bulbasaur", 1), ("Charmander", 4), ("Squirtle", 7)),
    "Johto": (("Chikorita", 152), ("Cyndaquil", 155), ("Totodile", 158)),
    "Hoenn": (("Treecko", 252), ("Torchic", 255), ("Mudkip", 258)),
    "Sinnoh": (("Turtwig", 387), ("Chimchar", 390), ("Piplup", 393)),
    "Unova": (("Snivy", 495), ("Tepig", 498), ("Oshawott", 501)),
    "Kalos": (("Chespin", 650), ("Fennekin", 653), ("Froakie", 656)),
    "Alola": (("Rowlet", 722), ("Litten", 725), ("Popplio", 728)),
    "Galar": (("Grookey", 810), ("Scorbunny", 813), ("Sobble", 816)),
    "Paldea": (("Sprigatito", 906), ("Fuecoco", 909), ("Quaxly", 912)),
}


async def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pokemon_guild_config (
                guild_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
                spawn_channel_id INTEGER, level_channel_id INTEGER,
                catch_log_channel_id INTEGER, leaderboard_channel_id INTEGER,
                weekly_leaderboard_channel_id INTEGER, weekly_leaderboard_next_at REAL NOT NULL DEFAULT 0,
                spawn_interval INTEGER NOT NULL DEFAULT 7200,
                despawn_seconds INTEGER NOT NULL DEFAULT 7200
            )
        """)
        # Upgrade the previous 15-minute default to the requested 2-hour wild timer.
        # Existing rows at 900 seconds were created by the old default.
        await db.execute("UPDATE pokemon_guild_config SET despawn_seconds=7200 WHERE despawn_seconds=900")
        await db.execute("UPDATE pokemon_guild_config SET spawn_interval=7200 WHERE spawn_interval=1800")
        columns = {row[1] for row in await (await db.execute("PRAGMA table_info(pokemon_guild_config)")).fetchall()}
        for column, definition in {"catch_log_channel_id": "INTEGER", "leaderboard_channel_id": "INTEGER", "weekly_leaderboard_channel_id": "INTEGER", "weekly_leaderboard_next_at": "REAL NOT NULL DEFAULT 0"}.items():
            if column not in columns:
                await db.execute(f"ALTER TABLE pokemon_guild_config ADD COLUMN {column} {definition}")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pokemon_members (
                guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                started INTEGER NOT NULL DEFAULT 0, starter_name TEXT, starter_id INTEGER,
                PRIMARY KEY (guild_id, user_id)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pokemon_owned (
                id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL, pokemon_name TEXT NOT NULL,
                pokemon_id INTEGER NOT NULL, level INTEGER NOT NULL DEFAULT 1,
                xp INTEGER NOT NULL DEFAULT 0, caught_at REAL NOT NULL,
                is_starter INTEGER NOT NULL DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pokemon_wild (
                guild_id INTEGER PRIMARY KEY, pokemon_name TEXT NOT NULL,
                pokemon_id INTEGER NOT NULL, sprite_url TEXT NOT NULL,
                spawned_at REAL NOT NULL, expires_at REAL NOT NULL,
                message_id INTEGER, channel_id INTEGER
            )
        """)
        # Create the table before inspecting/migrating its columns. Fresh installs
        # do not have pokemon_wild yet, while older databases need these additions.
        wild_columns = {row[1] for row in await (await db.execute("PRAGMA table_info(pokemon_wild)")).fetchall()}
        for column in ("message_id", "channel_id"):
            if column not in wild_columns:
                await db.execute(f"ALTER TABLE pokemon_wild ADD COLUMN {column} INTEGER")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pokemon_spawn_state (
                guild_id INTEGER PRIMARY KEY, next_spawn_at REAL NOT NULL DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pokemon_battle_cooldowns (
                guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                last_battle_at REAL NOT NULL,
                PRIMARY KEY (guild_id, user_id)
            )
        """)
        await db.commit()


async def get_config(guild_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM pokemon_guild_config WHERE guild_id=?", (guild_id,))
        row = await cur.fetchone()
    return dict(row) if row else {
        "guild_id": guild_id, "enabled": 0, "spawn_channel_id": None,
        "level_channel_id": None, "catch_log_channel_id": None, "leaderboard_channel_id": None,
        "weekly_leaderboard_channel_id": None, "weekly_leaderboard_next_at": 0,
        "spawn_interval": DEFAULT_SPAWN_INTERVAL,
        "despawn_seconds": DEFAULT_DESPAWN_SECONDS,
    }


async def save_config(guild_id: int, **changes):
    allowed = {"enabled", "spawn_channel_id", "level_channel_id", "catch_log_channel_id", "leaderboard_channel_id", "weekly_leaderboard_channel_id", "weekly_leaderboard_next_at", "spawn_interval", "despawn_seconds"}
    if not changes or any(key not in allowed for key in changes):
        raise ValueError("Unsupported Pokémon configuration field")
    current = await get_config(guild_id)
    current.update(changes)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO pokemon_guild_config
            (guild_id,enabled,spawn_channel_id,level_channel_id,catch_log_channel_id,leaderboard_channel_id,weekly_leaderboard_channel_id,weekly_leaderboard_next_at,spawn_interval,despawn_seconds)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(guild_id) DO UPDATE SET enabled=excluded.enabled,
            spawn_channel_id=excluded.spawn_channel_id,level_channel_id=excluded.level_channel_id,
            catch_log_channel_id=excluded.catch_log_channel_id,leaderboard_channel_id=excluded.leaderboard_channel_id,
            weekly_leaderboard_channel_id=excluded.weekly_leaderboard_channel_id,weekly_leaderboard_next_at=excluded.weekly_leaderboard_next_at,
            spawn_interval=excluded.spawn_interval,despawn_seconds=excluded.despawn_seconds
        """, (guild_id, current["enabled"], current["spawn_channel_id"], current["level_channel_id"],
              current["catch_log_channel_id"], current["leaderboard_channel_id"], current["weekly_leaderboard_channel_id"], current["weekly_leaderboard_next_at"], current["spawn_interval"], current["despawn_seconds"]))
        await db.commit()


async def get_profile(guild_id: int, user_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM pokemon_members WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        row = await cur.fetchone()
    return dict(row) if row else {"guild_id": guild_id, "user_id": user_id, "started": 0}


async def choose_starter(guild_id: int, user_id: int, name: str, pokemon_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute("SELECT started FROM pokemon_members WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        row = await cur.fetchone()
        if row and row[0]:
            await db.rollback()
            return False
        await db.execute("""
            INSERT INTO pokemon_members(guild_id,user_id,started,starter_name,starter_id)
            VALUES(?,?,1,?,?)
            ON CONFLICT(guild_id,user_id) DO UPDATE SET started=1,
            starter_name=excluded.starter_name,starter_id=excluded.starter_id
        """, (guild_id, user_id, name, pokemon_id))
        await db.execute("""
            INSERT INTO pokemon_owned(guild_id,user_id,pokemon_name,pokemon_id,level,xp,caught_at,is_starter)
            VALUES(?,?,?, ?,1,0,?,1)
        """, (guild_id, user_id, name, pokemon_id, time.time()))
        await db.commit()
        return True


async def get_wild(guild_id: int) -> Optional[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM pokemon_wild WHERE guild_id=?", (guild_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def spawn_wild(guild_id: int, pokemon_name: str, pokemon_id: int, sprite_url: str, despawn_seconds: int, message_id: int = None, channel_id: int = None):
    now = time.time()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO pokemon_wild(guild_id,pokemon_name,pokemon_id,sprite_url,spawned_at,expires_at,message_id,channel_id)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(guild_id) DO UPDATE SET pokemon_name=excluded.pokemon_name,
            pokemon_id=excluded.pokemon_id,sprite_url=excluded.sprite_url,
            spawned_at=excluded.spawned_at,expires_at=excluded.expires_at,
            message_id=excluded.message_id,channel_id=excluded.channel_id
        """, (guild_id, pokemon_name, pokemon_id, sprite_url, now, now + despawn_seconds, message_id, channel_id))
        await db.commit()


async def catch_wild(guild_id: int, user_id: int, pokemon_name: str) -> Optional[dict]:
    now = time.time()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM pokemon_wild WHERE guild_id=?", (guild_id,))
        wild = await cur.fetchone()
        if not wild or wild["expires_at"] <= now or wild["pokemon_name"].casefold() != pokemon_name.casefold().strip():
            await db.rollback()
            return None
        cur = await db.execute("SELECT started FROM pokemon_members WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        profile = await cur.fetchone()
        if not profile or not profile["started"]:
            await db.rollback()
            raise PermissionError("Tap the **Start Journey** button on the wild Pokémon card to choose a region and starter first. 🌱")
        await db.execute("""
            INSERT INTO pokemon_owned(guild_id,user_id,pokemon_name,pokemon_id,level,xp,caught_at,is_starter)
            VALUES(?,?,?,?,1,0,?,0)
        """, (guild_id, user_id, wild["pokemon_name"], wild["pokemon_id"], now))
        await db.execute("DELETE FROM pokemon_wild WHERE guild_id=?", (guild_id,))
        await db.commit()
        return dict(wild)


async def get_collection(guild_id: int, user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("""
            SELECT * FROM pokemon_owned WHERE guild_id=? AND user_id=?
            ORDER BY level DESC, pokemon_id ASC, caught_at ASC
        """, (guild_id, user_id))
        return [dict(row) for row in await cur.fetchall()]


def pokemon_power(pokemon: dict) -> int:
    return max(1, int(pokemon.get("level", 1)) * 12 + int(pokemon.get("pokemon_id", 1)) % 17)


async def claim_battle_cooldown(guild_id: int, user_ids: list[int], cooldown_seconds: int = 60) -> int:
    """Reserve a battle for both trainers; return remaining seconds or zero if allowed."""
    now = time.time()
    unique_ids = sorted(set(user_ids))
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        for user_id in unique_ids:
            cur = await db.execute(
                "SELECT last_battle_at FROM pokemon_battle_cooldowns WHERE guild_id=? AND user_id=?",
                (guild_id, user_id),
            )
            row = await cur.fetchone()
            if row:
                remaining = cooldown_seconds - (now - row[0])
                if remaining > 0:
                    await db.rollback()
                    return max(1, int(remaining + 0.999))
        for user_id in unique_ids:
            await db.execute("""
                INSERT INTO pokemon_battle_cooldowns(guild_id,user_id,last_battle_at)
                VALUES(?,?,?)
                ON CONFLICT(guild_id,user_id) DO UPDATE SET last_battle_at=excluded.last_battle_at
            """, (guild_id, user_id, now))
        await db.commit()
    return 0


async def add_battle_xp(guild_id: int, user_id: int, pokemon_row_id: int, amount: int = 25):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT level,xp FROM pokemon_owned WHERE id=? AND guild_id=? AND user_id=?",
                               (pokemon_row_id, guild_id, user_id))
        row = await cur.fetchone()
        if not row:
            return None
        level, xp = row
        xp += amount
        leveled = False
        while xp >= level * 100:
            xp -= level * 100
            level += 1
            leveled = True
        await db.execute("UPDATE pokemon_owned SET level=?,xp=? WHERE id=?", (level, xp, pokemon_row_id))
        await db.commit()
        return {"level": level, "xp": xp, "leveled": leveled}


async def leaderboard(guild_id: int, limit: int = 10):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("""
            SELECT user_id,COUNT(*) AS caught_count,MAX(level) AS highest_level,
                   MAX(level * 12 + (pokemon_id % 17)) AS highest_power,SUM(level) AS total_levels
            FROM pokemon_owned WHERE guild_id=? GROUP BY user_id
            ORDER BY highest_level DESC,highest_power DESC,total_levels DESC,caught_count DESC LIMIT ?
        """, (guild_id, limit))
        return [dict(row) for row in await cur.fetchall()]


async def fetch_pokemon(pokemon_id: int) -> dict:
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(POKE_API.format(pokemon_id=pokemon_id)) as response:
            if response.status != 200:
                raise RuntimeError(f"PokeAPI returned HTTP {response.status}")
            data = await response.json()

        sprites = data.get("sprites", {})
        animated = sprites.get("versions", {}).get("generation-v", {}).get("black-white", {}).get("animated", {})
        sprite = animated.get("front_default") or sprites.get("front_default") or ANIMATED_SPRITE.format(pokemon_id=pokemon_id)
        types = [entry["type"]["name"].title() for entry in data.get("types", [])]
        type_icons = {"Normal":"⚪","Fire":"🔥","Water":"💧","Electric":"⚡","Grass":"🌿","Ice":"❄️","Fighting":"🥊","Poison":"☠️","Ground":"🟤","Flying":"🪽","Psychic":"🔮","Bug":"🐛","Rock":"🪨","Ghost":"👻","Dragon":"🐉","Dark":"🌑","Steel":"⚙️","Fairy":"✨"}
        type_label = " / ".join(f"{type_icons.get(kind, '🔹')} {kind}" for kind in types) or "🔹 Unknown"
        stage = "Stage 1 • Basic"
        try:
            # Reuse the still-open session for species and evolution-chain lookups.
            async with session.get(data["species"]["url"]) as species_response:
                if species_response.status == 200:
                    species_data = await species_response.json()
                    chain_url = species_data.get("evolution_chain", {}).get("url")
                    if chain_url:
                        async with session.get(chain_url) as chain_response:
                            if chain_response.status == 200:
                                node = (await chain_response.json()).get("chain", {})
                                current = data.get("name", "").lower()

                                def find_evolution_stage(evolution_node, depth=0):
                                    species_name = evolution_node.get("species", {}).get("name", "").lower()
                                    if species_name == current:
                                        return depth
                                    for evolved in evolution_node.get("evolves_to", []):
                                        found = find_evolution_stage(evolved, depth + 1)
                                        if found is not None:
                                            return found
                                    return None

                                index = find_evolution_stage(node)
                                if index is not None:
                                    stage = f"Stage {index + 1} • " + ("Basic" if index == 0 else "Evolution")
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError):
            log.warning("Could not fetch Pokémon evolution data for ID %s", pokemon_id)
        return {"id": pokemon_id, "name": str(data.get("name", f"pokemon-{pokemon_id}")).title(), "sprite": sprite, "types": types, "type_label": type_label, "stage": stage}


class WildCatchView(discord.ui.View):
    """One-click catch; no manual name entry required."""
    def __init__(self, guild_id: int, pokemon_name: str):
        super().__init__(timeout=None)
        self.guild_id, self.pokemon_name, self.spawn_message = guild_id, pokemon_name, None

    def disable_catch_button(self):
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True

    @discord.ui.button(label="Catch Pokémon", emoji="🎀", style=discord.ButtonStyle.success, custom_id="pokemon:wild_catch")
    async def catch_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or interaction.guild.id != self.guild_id:
            return await interaction.response.send_message("This wild Pokémon belongs to another server. 🌿", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        profile = await get_profile(self.guild_id, interaction.user.id)
        if not profile.get("started"):
            embed = discord.Embed(
                title="🌱 LOVE Pokémon • Start Your Journey",
                description=(
                    "A wild Pokémon is waiting for you! 💗\n\n"
                    "Before you can catch Pokémon, choose your home region and your first starter.\n"
                    "Tap **Start Journey** below to pick your region, then choose one of its three starters. 🌍"
                ),
                color=discord.Color(0xA7D8F4),
            )
            embed.set_footer(text="Your Pokémon adventure begins here • LOVE Pokémon ♡")
            return await interaction.followup.send(embed=embed, view=JourneyStartView(self.guild_id, interaction.user.id), ephemeral=True)
        try:
            wild = await catch_wild(self.guild_id, interaction.user.id, self.pokemon_name)
        except PermissionError as exc:
            return await interaction.followup.send(str(exc), ephemeral=True)
        if not wild:
            self.disable_catch_button()
            if self.spawn_message:
                try:
                    await self.spawn_message.edit(view=self)
                except discord.HTTPException:
                    pass
            return await interaction.followup.send("This Pokémon has already been caught or escaped. 🌱", ephemeral=True)
        self.disable_catch_button()
        if self.spawn_message:
            try:
                await self.spawn_message.edit(view=self)
            except discord.HTTPException:
                log.warning("Could not disable caught Pokémon button in guild %s", self.guild_id)
        name = discord.utils.escape_markdown(wild["pokemon_name"])
        member = discord.utils.escape_markdown(interaction.user.display_name)
        await animate_interaction_success(interaction, "Pokémon Caught! 🎉", f"**{member}** caught **{name}** and added it to their collection! 💗", 0xA7D8F4, "🎉  ✧  🌿  ✧  🎒", ephemeral=True)
        await log_pokemon_catch(interaction.client, self.guild_id, interaction.user, wild["pokemon_name"])

def pokemon_embed(name: str, sprite: str, description: str, title: str = "🌿 A wild Pokémon appeared!", type_label: str = "🔹 Unknown", stage: str = "Stage 1 • Basic"):
    embed = discord.Embed(
        title=title,
        description=f"{description}\n\n**Type**  {type_label}\n**Evolution**  🌱 {stage}",
        color=discord.Color(0xB9E6D3),
    )
    # Large official artwork in the embed; keep the animated sprite as a small thumbnail.
    match = re.search(r"/(\d+)\.(?:gif|png)$", sprite)
    if match:
        pokemon_id = match.group(1)
        embed.set_image(url=f"https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/official-artwork/{pokemon_id}.png")
    else:
        embed.set_image(url=sprite)
    embed.set_thumbnail(url=sprite)
    embed.set_footer(text="♡ LOVE Pokémon • Catch it with the button below • Gotta catch 'em all! ♡")
    return embed


async def post_pokemon_leaderboard(bot, guild_id: int, weekly: bool = False):
    config = await get_config(guild_id)
    key = "weekly_leaderboard_channel_id" if weekly else "leaderboard_channel_id"
    channel_id = config.get(key)
    channel = bot.get_channel(channel_id) if channel_id else None
    if channel_id and not isinstance(channel, discord.TextChannel):
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.HTTPException, discord.NotFound, discord.Forbidden):
            channel = None
    if not isinstance(channel, discord.TextChannel):
        if weekly and channel_id:
            await save_config(guild_id, weekly_leaderboard_next_at=time.time() + 300)
        return False
    if weekly:
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT user_id,COUNT(*) AS caught_count,MAX(level) AS highest_level,SUM(level) AS total_levels FROM pokemon_owned WHERE guild_id=? AND caught_at>=? AND is_starter=0 GROUP BY user_id ORDER BY caught_count DESC,highest_level DESC,total_levels DESC LIMIT 10", (guild_id, time.time() - 7 * 86400))
            rows = [dict(row) for row in await cur.fetchall()]
    else:
        rows = await leaderboard(guild_id, limit=10)
    embed = discord.Embed(title=("📅 Weekly Pokémon Trainer Top 10" if weekly else "🏆 Pokémon Trainer Leaderboard"), color=discord.Color(0xA7D8F4), timestamp=discord.utils.utcnow())
    if weekly:
        embed.description = "\n".join(f"**#{rank}** <@{row['user_id']}> — caught {row['caught_count']} this week · highest Lv. {row['highest_level']}" for rank, row in enumerate(rows, 1)) or "No Pokémon caught this week yet! 🌱"
    else:
        embed.description = "\n".join(f"**#{rank}** <@{row['user_id']}> — highest Lv. {row['highest_level']} · caught {row['caught_count']} · total levels {row['total_levels']}" for rank, row in enumerate(rows, 1)) or "No trainers yet. Catch a wild Pokémon and tap Start Journey to begin! 🌱"
    embed.set_footer(text="LOVE Pokémon • Trainer rankings ♡")
    try:
        await channel.send(embed=embed)
        if weekly:
            await save_config(guild_id, weekly_leaderboard_next_at=time.time() + 7 * 86400)
        return True
    except discord.HTTPException:
        log.exception("Could not post Pokémon leaderboard for guild %s", guild_id)
        if weekly:
            await save_config(guild_id, weekly_leaderboard_next_at=time.time() + 300)
        return False


async def log_pokemon_catch(bot, guild_id: int, member, pokemon_name: str):
    config = await get_config(guild_id)
    channel_id = config.get("catch_log_channel_id")
    channel = bot.get_channel(channel_id) if channel_id else None
    if channel_id and not isinstance(channel, discord.TextChannel):
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.HTTPException, discord.NotFound, discord.Forbidden):
            channel = None
    if isinstance(channel, discord.TextChannel):
        embed = discord.Embed(title="🎉 Pokémon Catch Log", color=discord.Color(0xA7D8F4),
            description=f"**Trainer:** {member.mention} ({discord.utils.escape_markdown(member.display_name)})\n**Caught:** {discord.utils.escape_markdown(pokemon_name)}",
            timestamp=discord.utils.utcnow())
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_footer(text="LOVE Pokémon • Catch activity ♡")
        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            log.exception("Could not post Pokémon catch log in guild %s", guild_id)
    await post_pokemon_leaderboard(bot, guild_id)


class JourneyStartView(discord.ui.View):
    """Prompts new trainers to start from the wild-catch button, not a command."""
    def __init__(self, guild_id: int, user_id: int):
        super().__init__(timeout=180)
        self.guild_id, self.user_id = guild_id, user_id

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id or interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This journey setup belongs to the trainer who clicked Catch Pokémon. 🌱", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Start Journey", emoji="🌱", style=discord.ButtonStyle.success)
    async def start_journey(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = discord.Embed(
            title="🌍 LOVE Pokémon • Choose Your Region",
            description=(
                "Welcome, Trainer! 🌱\n\n"
                "First select the Pokémon **Region / Place** you want to begin in.\n"
                "Then you'll choose one of that region's original three starter Pokémon. 💗"
            ),
            color=discord.Color(0xA7D8F4),
        )
        embed.set_footer(text="Step 1 of 2 • Select your region ♡")
        await interaction.response.edit_message(embed=embed, view=RegionSelectView(self.guild_id, self.user_id))


class RegionSelectView(discord.ui.View):
    """First step of the journey: trainer chooses a region before its starters appear."""
    def __init__(self, guild_id: int, user_id: int):
        super().__init__(timeout=180)
        self.guild_id, self.user_id = guild_id, user_id
        options = [
            discord.SelectOption(label=region, value=region, description=f"Choose the original {region} starter trio")
            for region in REGION_STARTERS
        ]
        select = discord.ui.Select(
            placeholder="🌍 First Select • Choose your Pokémon Region",
            min_values=1, max_values=1, options=options, row=0,
        )
        select.callback = self.region_selected
        self.add_item(select)

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("This journey setup belongs to the trainer who started it. 🌱", ephemeral=True)
            return False
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("Choose your region in the server where your journey began. 🌿", ephemeral=True)
            return False
        return True

    async def region_selected(self, interaction: discord.Interaction):
        region = interaction.data.get("values", [None])[0]
        starters = REGION_STARTERS.get(region)
        if not starters:
            return await interaction.response.send_message("That region is not available. Please choose again. 🌍", ephemeral=True)
        embed = discord.Embed(
            title=f"🌱 LOVE Pokémon • {region} Starter Selection",
            description=(
                f"You chose **{region}**!\n\n"
                "Here are this region's original three starter Pokémon. "
                "Choose **one** to begin your journey. Your choice is permanent. 💗"
            ),
            color=discord.Color(0xA7D8F4),
        )
        for name, pokemon_id in starters:
            embed.add_field(name=name, value=f"Pokémon #{pokemon_id:03d}", inline=True)
            embed.set_thumbnail(url=STATIC_SPRITE.format(pokemon_id=pokemon_id))
        embed.set_footer(text="Step 2 of 2 • Tap a starter button to choose ♡")
        await interaction.response.edit_message(embed=embed, view=StarterChoiceView(self.guild_id, self.user_id, region, starters))


class StarterChoiceView(discord.ui.View):
    """Displays exactly the three starters for the selected region."""
    def __init__(self, guild_id: int, user_id: int, region: str, starters):
        super().__init__(timeout=180)
        self.guild_id, self.user_id, self.region = guild_id, user_id, region
        styles = (discord.ButtonStyle.success, discord.ButtonStyle.danger, discord.ButtonStyle.primary)
        emojis = ("🌿", "🔥", "💧")
        for index, (name, pokemon_id) in enumerate(starters):
            button = discord.ui.Button(label=name, emoji=emojis[index], style=styles[index], row=0)
            async def callback(interaction: discord.Interaction, starter_name=name, starter_id=pokemon_id):
                await self.select(interaction, starter_name, starter_id)
            button.callback = callback
            self.add_item(button)

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("This starter selection belongs to the trainer who started it. 🌱", ephemeral=True)
            return False
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("Choose your starter in the server where your journey began. 🌿", ephemeral=True)
            return False
        return True

    async def select(self, interaction: discord.Interaction, name: str, pokemon_id: int):
        ok = await choose_starter(self.guild_id, self.user_id, name, pokemon_id)
        if not ok:
            await interaction.response.edit_message(content="Your Pokémon journey has already started! Use L.pokemon to view your collection.", embed=None, view=None)
            return
        sprite = ANIMATED_SPRITE.format(pokemon_id=pokemon_id)
        embed = pokemon_embed(
            name, sprite,
            f"**{discord.utils.escape_markdown(interaction.user.display_name)}**, your **{self.region}** journey begins with **{name}**!\n\n"
            "Click the Catch Pokémon button when a wild Pokémon appears, and use L.battle @member to challenge another trainer.",
            "🎉 Starter chosen!",
        )
        embed.set_footer(text=f"🌍 {self.region} Journey • LOVE Pokémon ♡")
        await interaction.response.edit_message(embed=embed, content=None, view=None)


class SpawnTimerModal(discord.ui.Modal, title="⏱️ Pokémon spawn timer"):
    minutes = discord.ui.TextInput(label="Minutes between spawns (5–240)", default="120", min_length=1, max_length=3)

    def __init__(self, guild_id: int):
        super().__init__()
        self.guild_id = guild_id

    async def on_submit(self, interaction: discord.Interaction):
        try:
            minutes = int(self.minutes.value.strip())
            if not 5 <= minutes <= 240:
                raise ValueError
        except ValueError:
            return await interaction.response.send_message("Choose a timer from 5 to 240 minutes.", ephemeral=True)
        await save_config(self.guild_id, spawn_interval=minutes * 60)
        await animate_interaction_success(interaction, "Pokémon Spawn Timer Saved!", f"Wild Pokémon will spawn every **{minutes} minutes**. ⏱️", 0xA7D8F4, "⏱️  ✧  🌿  ✧  💗")


class PokemonPanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is required for Pokémon setup. 🎀", ephemeral=True)
            return False
        return True

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="🔎 Search wild Pokémon spawn channel", channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=0)
    async def spawn_channel(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        channel = select.values[0]
        await save_config(self.guild_id, spawn_channel_id=channel.id)
        await animate_interaction_success(interaction, "Pokémon Spawn Channel Saved!", f"Wild Pokémon will appear in {channel.mention}. 🌿", 0xA7D8F4, "📍  ✧  🌿  ✧  💗")

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="🔎 Search Pokémon level-up channel", channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=1)
    async def level_channel(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        channel = select.values[0]
        await save_config(self.guild_id, level_channel_id=channel.id)
        await animate_interaction_success(interaction, "Level-Up Channel Saved!", f"Level-up notices will be sent to {channel.mention}. ✨", 0xA7D8F4, "📍  ✧  ⭐  ✧  💗")

    @discord.ui.button(label="More Channels", emoji="🧾", style=discord.ButtonStyle.secondary, row=2)
    async def more_channels(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Choose catch logs and leaderboard channels:", view=PokemonExtraChannelsView(self.guild_id), ephemeral=True)

    @discord.ui.button(label="Set Spawn Timer", emoji="⏱️", style=discord.ButtonStyle.secondary, row=2)
    async def timer(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SpawnTimerModal(self.guild_id))

    @discord.ui.button(label="Toggle Auto Spawn", emoji="🌿", style=discord.ButtonStyle.success, row=2)
    async def toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        config = await get_config(self.guild_id)
        enabled = not bool(config["enabled"])
        await save_config(self.guild_id, enabled=int(enabled))
        await animate_interaction_success(interaction, "Pokémon Auto Spawn Updated!", f"Automatic wild Pokémon spawning is now **{'ON 🟢' if enabled else 'OFF ⚪'}**.", 0xA7D8F4, "🔄  ✧  🌿  ✧  💗")

    @discord.ui.button(label="Leaderboard", emoji="🏆", style=discord.ButtonStyle.primary, row=3)
    async def ranks(self, interaction: discord.Interaction, button: discord.ui.Button):
        await send_leaderboard(interaction)


class PokemonExtraChannelsView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=180)
        self.guild_id = guild_id

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is required. 🎀", ephemeral=True)
            return False
        return True

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="🔎 Select catch/claim log channel", channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=0)
    async def logs(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        channel = select.values[0]
        await save_config(self.guild_id, catch_log_channel_id=channel.id)
        await animate_interaction_success(interaction, "Pokémon Catch Logs Saved!", f"Catch and claim reports will be sent to {channel.mention}. 🌿", 0xA7D8F4, "🧾  ✧  🌿  ✧  💗")

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="🔎 Select trainer leaderboard channel", channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=1)
    async def leaderboard(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        channel = select.values[0]
        await save_config(self.guild_id, leaderboard_channel_id=channel.id)
        await animate_interaction_success(interaction, "Pokémon Leaderboard Channel Saved!", f"Trainer leaderboard will post in {channel.mention}. 🏆", 0xA7D8F4, "🏆  ✧  🌿  ✧  💗")

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="🔎 Select weekly Top 10 channel", channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=2)
    async def weekly(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        channel = select.values[0]
        await save_config(self.guild_id, weekly_leaderboard_channel_id=channel.id, weekly_leaderboard_next_at=time.time() + 7 * 86400)
        await animate_interaction_success(interaction, "Weekly Pokémon Top 10 Saved!", f"Weekly trainer Top 10 will post in {channel.mention} every 7 days. 🏆", 0xA7D8F4, "📅  ✧  🌿  ✧  💗")


async def send_leaderboard(interaction: discord.Interaction):
    rows = await leaderboard(interaction.guild.id)
    embed = discord.Embed(title="🏆 Pokémon Trainer Leaderboard", color=discord.Color(0xF4B8D7))
    if not rows:
        embed.description = "No trainers yet. Catch a wild Pokémon and tap Start Journey to begin! 🌱"
    else:
        lines = []
        for rank, row in enumerate(rows, 1):
            member = interaction.guild.get_member(row["user_id"])
            name = member.display_name if member else f"Trainer {row['user_id']}"
            lines.append(f"**{rank}. {discord.utils.escape_markdown(name)}** — highest Lv. {row['highest_level']} • Power {row['highest_power']} • caught {row['caught_count']} • total levels {row['total_levels']}")
        embed.description = "\n".join(lines)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@app_commands.command(name="pokemon", description="Open LOVE Pokémon game control panel")
@app_commands.guild_only()
async def pokemon_panel(interaction: discord.Interaction):
    if not interaction.guild or not interaction.user.guild_permissions.manage_guild:
        return await interaction.response.send_message("Manage Server permission is required for this panel. 🎀", ephemeral=True)
    config = await get_config(interaction.guild.id)
    spawn_channel = interaction.guild.get_channel(config.get("spawn_channel_id"))
    level_channel = interaction.guild.get_channel(config.get("level_channel_id"))
    embed = discord.Embed(
        title="🌿 LOVE Pokémon • Control Panel",
        description=(
            "Configure wild spawns, timer, level-up notices and leaderboard.\n\n"
            f"**Spawn channel:** {spawn_channel.mention if spawn_channel else 'Not set'}\n"
            f"**Level channel:** {level_channel.mention if level_channel else 'Not set'}\n"
            f"**Catch logs:** {interaction.guild.get_channel(config.get('catch_log_channel_id')).mention if interaction.guild.get_channel(config.get('catch_log_channel_id')) else 'Not set'}\n"
            f"**Leaderboard:** {interaction.guild.get_channel(config.get('leaderboard_channel_id')).mention if interaction.guild.get_channel(config.get('leaderboard_channel_id')) else 'Not set'}\n"
            f"**Weekly Top 10:** {interaction.guild.get_channel(config.get('weekly_leaderboard_channel_id')).mention if interaction.guild.get_channel(config.get('weekly_leaderboard_channel_id')) else 'Not set'}\n"
            f"**Auto spawn:** {'ON 🟢' if config['enabled'] else 'OFF ⚪'}\n"
            f"**Spawn interval:** {config['spawn_interval']//60} minutes\n"
            f"**Wild Pokémon expires:** {config['despawn_seconds']//60} minutes"
        ),
        color=discord.Color(0xA7D8F4),
    )
    embed.set_footer(text="Admin panel • LOVE Pokémon ♡")
    await interaction.response.send_message(embed=embed, view=PokemonPanel(interaction.guild.id), ephemeral=True)


@app_commands.command(name="pokemon-leaderboard", description="View the Pokémon trainer leaderboard")
@app_commands.guild_only()
async def pokemon_leaderboard(interaction: discord.Interaction):
    await send_leaderboard(interaction)


class PokemonGame:
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.spawn_task = None

    async def setup(self):
        await init_db()
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute("SELECT guild_id,pokemon_name,message_id,channel_id,expires_at FROM pokemon_wild")
            active_wild = await cur.fetchall()
        for guild_id, pokemon_name, message_id, channel_id, expires_at in active_wild:
            if message_id and expires_at > time.time():
                view = WildCatchView(guild_id, pokemon_name)
                self.bot.add_view(view, message_id=message_id)
                channel = self.bot.get_channel(channel_id) if channel_id else None
                if channel is None and channel_id:
                    try:
                        channel = await self.bot.fetch_channel(channel_id)
                    except (discord.HTTPException, discord.NotFound, discord.Forbidden):
                        channel = None
                if isinstance(channel, discord.TextChannel):
                    try:
                        view.spawn_message = await channel.fetch_message(message_id)
                    except (discord.HTTPException, discord.NotFound, discord.Forbidden):
                        log.warning("Could not restore active wild catch message %s in guild %s", message_id, guild_id)
        self.bot.tree.add_command(pokemon_panel)
        self.bot.tree.add_command(pokemon_leaderboard)
        # Explicit wrapper callbacks give discord.py a clean command signature.
        # Passing bound methods directly can confuse signature inspection on some versions.
        async def catch(ctx: commands.Context, *, pokemon_name: str):
            await self.catch_command(ctx, pokemon_name=pokemon_name)

        async def pokemon(ctx: commands.Context):
            await self.collection_command(ctx)

        async def battle(ctx: commands.Context, opponent: Optional[discord.Member] = None):
            await self.battle_command(ctx, opponent=opponent)

        self.bot.add_command(commands.Command(catch, name="catch"))
        self.bot.add_command(commands.Command(pokemon, name="pokemon"))
        self.bot.add_command(commands.Command(battle, name="battle"))
        if self.spawn_task is None or self.spawn_task.done():
            self.spawn_task = asyncio.create_task(self.spawn_loop())

    async def catch_command(self, ctx: commands.Context, *, pokemon_name: str):
        if not ctx.guild:
            return await ctx.send("Pokémon catching works inside a server only. 🌿")
        try:
            wild = await catch_wild(ctx.guild.id, ctx.author.id, pokemon_name)
        except PermissionError as exc:
            return await ctx.send(str(exc))
        if not wild:
            current = await get_wild(ctx.guild.id)
            if current and current["expires_at"] > time.time():
                return await ctx.send("That Pokémon name didn't match! Try again, Trainer. 🌱")
            return await ctx.send("No wild Pokémon is here right now. Wait for the next spawn in the spawn channel! 🌱")
        embed = pokemon_embed(wild["pokemon_name"], wild["sprite_url"], f"**{discord.utils.escape_markdown(ctx.author.display_name)}** caught **{wild['pokemon_name']}**!\n\n🎉 Added to your collection at Level 1.", "🎉 Pokémon caught!")
        await animate_prefix_success(ctx, "Pokémon Caught! 🎉", f"**{discord.utils.escape_markdown(ctx.author.display_name)}** caught **{wild['pokemon_name']}** and added it to their collection! 💗", 0xA7D8F4, "🎉  ✧  🌿  ✧  🎒", final_embed=embed)
        await log_pokemon_catch(ctx.bot, ctx.guild.id, ctx.author, wild["pokemon_name"])

    async def collection_command(self, ctx: commands.Context):
        if not ctx.guild:
            return await ctx.send("Use this inside a server. 🌿")
        profile = await get_profile(ctx.guild.id, ctx.author.id)
        if not profile.get("started"):
            return await ctx.send("Tap **Start Journey** on a wild Pokémon card and choose your starter first! 🌱")
        collection = await get_collection(ctx.guild.id, ctx.author.id)
        embed = discord.Embed(title=f"🎒 {discord.utils.escape_markdown(ctx.author.display_name)} • Pokémon Collection", color=discord.Color(0xA7D8F4))
        if not collection:
            embed.description = "Your collection is empty. Catch a wild Pokémon to begin!"
        else:
            embed.description = "\n".join(f"**{p['pokemon_name']}** — Level {p['level']} • Power {pokemon_power(p)} • {'Starter' if p['is_starter'] else 'Caught'}" for p in collection[:20])
            embed.set_footer(text=f"Pokémon owned: {len(collection)} • LOVE Pokémon ♡")
            embed.set_thumbnail(url=ANIMATED_SPRITE.format(pokemon_id=collection[0]["pokemon_id"]))
        await ctx.send(embed=embed)

    async def battle_command(self, ctx: commands.Context, opponent: Optional[discord.Member] = None):
        if not ctx.guild:
            return await ctx.send("Trainer battles work inside a server only. ⚔️")
        if not opponent or opponent.bot or opponent.id == ctx.author.id:
            return await ctx.send("Challenge another trainer with L.battle @member. ⚔️")
        challenger = await get_collection(ctx.guild.id, ctx.author.id)
        defender = await get_collection(ctx.guild.id, opponent.id)
        if not challenger or not defender:
            return await ctx.send("Both trainers need to start their journey from a wild Pokémon's Start Journey button and own at least one Pokémon.")
        remaining = await claim_battle_cooldown(ctx.guild.id, [ctx.author.id, opponent.id], 60)
        if remaining:
            return await ctx.send(f"Both trainers need to wait **{remaining}s** before another battle. ⚔️")
        left = max(challenger, key=pokemon_power)
        right = max(defender, key=pokemon_power)
        left_power, right_power = pokemon_power(left), pokemon_power(right)
        winner = ctx.author if left_power >= right_power else opponent
        winner_pokemon = left if winner.id == ctx.author.id else right
        reward = await add_battle_xp(ctx.guild.id, winner.id, winner_pokemon["id"], 25)
        embed = discord.Embed(title="⚔️ Pokémon Trainer Battle", color=discord.Color(0xF4B8D7))
        embed.description = (
            f"{discord.utils.escape_markdown(ctx.author.display_name)} sent out **{left['pokemon_name']} Lv.{left['level']}** (Power {left_power})\n"
            f"{discord.utils.escape_markdown(opponent.display_name)} sent out **{right['pokemon_name']} Lv.{right['level']}** (Power {right_power})\n\n"
            f"🏆 **{discord.utils.escape_markdown(winner.display_name)} wins!**\n"
            f"**{winner_pokemon['pokemon_name']}** earned 25 XP."
        )
        if reward and reward["leveled"]:
            embed.add_field(name="✨ Level Up!", value=f"{winner_pokemon['pokemon_name']} reached Level {reward['level']}!", inline=False)
            config = await get_config(ctx.guild.id)
            channel = ctx.guild.get_channel(config.get("level_channel_id"))
            if channel:
                await channel.send(f"✨ {winner.mention}'s **{winner_pokemon['pokemon_name']}** reached Level **{reward['level']}**! 🎉")
        await animate_prefix_success(ctx, "Trainer Battle Complete! ⚔️", f"**{discord.utils.escape_markdown(winner.display_name)}** won the battle and earned **25 XP**! 🏆", 0xF4B8D7, "⚔️  ✧  🏆  ✧  💗", final_embed=embed)

    async def spawn_loop(self):
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            try:
                for guild in list(self.bot.guilds):
                    config = await get_config(guild.id)
                    if config.get("weekly_leaderboard_channel_id") and config.get("weekly_leaderboard_next_at", 0) <= time.time():
                        await post_pokemon_leaderboard(self.bot, guild.id, weekly=True)
                    if not config["enabled"] or not config["spawn_channel_id"]:
                        continue
                    wild = await get_wild(guild.id)
                    now = time.time()
                    if wild and wild["expires_at"] > now:
                        continue
                    if wild:
                        async with aiosqlite.connect(DB_PATH) as db:
                            await db.execute("DELETE FROM pokemon_wild WHERE guild_id=?", (guild.id,))
                            await db.commit()
                    async with aiosqlite.connect(DB_PATH) as db:
                        db.row_factory = aiosqlite.Row
                        cur = await db.execute("SELECT next_spawn_at FROM pokemon_spawn_state WHERE guild_id=?", (guild.id,))
                        state = await cur.fetchone()
                    if state and state["next_spawn_at"] > now:
                        continue
                    pokemon_id = random.randint(1, 151)
                    try:
                        pokemon = await fetch_pokemon(pokemon_id)
                    except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError):
                        log.exception("PokeAPI fetch failed for guild %s", guild.id)
                        continue
                    channel = guild.get_channel(config["spawn_channel_id"])
                    if not isinstance(channel, discord.TextChannel):
                        log.warning("Pokémon spawn skipped for guild %s: configured channel is missing/not text", guild.id)
                        continue
                    message = (
                        f"୨୧ **A wild {discord.utils.escape_markdown(pokemon['name'])} appeared!** 🌿\n\n"
                        f"💞 **Catch:** Click the **Catch Pokémon** button below!\n"
                        "*Quick, before it escapes! ⏳*"
                    )
                    embed = pokemon_embed(
                        pokemon["name"], pokemon["sprite"], message,
                        type_label=pokemon.get("type_label", "🔹 Unknown"),
                        stage=pokemon.get("stage", "Stage 1 • Basic"),
                    )
                    try:
                        view = WildCatchView(guild.id, pokemon["name"])
                        spawn_message = await channel.send(embed=embed, view=view)
                        view.spawn_message = spawn_message
                    except discord.HTTPException:
                        log.exception("Pokémon spawn message failed for guild %s; wild spawn not saved", guild.id)
                        continue
                    # Save the wild spawn and advance timer only after Discord confirms the post.
                    await spawn_wild(guild.id, pokemon["name"], pokemon["id"], pokemon["sprite"], config["despawn_seconds"], spawn_message.id, channel.id)
                    async with aiosqlite.connect(DB_PATH) as db:
                        await db.execute("""
                            INSERT INTO pokemon_spawn_state(guild_id,next_spawn_at) VALUES(?,?)
                            ON CONFLICT(guild_id) DO UPDATE SET next_spawn_at=excluded.next_spawn_at
                        """, (guild.id, now + config["spawn_interval"]))
                        await db.commit()
            except Exception:
                log.exception("Pokémon spawn scheduler error")
            await asyncio.sleep(30)


game = None


async def setup(bot: commands.Bot):
    global game
    game = PokemonGame(bot)
    await game.setup()
