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


async def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pokemon_guild_config (
                guild_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
                spawn_channel_id INTEGER, level_channel_id INTEGER,
                spawn_interval INTEGER NOT NULL DEFAULT 7200,
                despawn_seconds INTEGER NOT NULL DEFAULT 7200
            )
        """)
        # Upgrade the previous 15-minute default to the requested 2-hour wild timer.
        # Existing rows at 900 seconds were created by the old default.
        await db.execute("UPDATE pokemon_guild_config SET despawn_seconds=7200 WHERE despawn_seconds=900")
        await db.execute("UPDATE pokemon_guild_config SET spawn_interval=7200 WHERE spawn_interval=1800")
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
                spawned_at REAL NOT NULL, expires_at REAL NOT NULL
            )
        """)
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
        "level_channel_id": None, "spawn_interval": DEFAULT_SPAWN_INTERVAL,
        "despawn_seconds": DEFAULT_DESPAWN_SECONDS,
    }


async def save_config(guild_id: int, **changes):
    allowed = {"enabled", "spawn_channel_id", "level_channel_id", "spawn_interval", "despawn_seconds"}
    if not changes or any(key not in allowed for key in changes):
        raise ValueError("Unsupported Pokémon configuration field")
    current = await get_config(guild_id)
    current.update(changes)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO pokemon_guild_config
            (guild_id,enabled,spawn_channel_id,level_channel_id,spawn_interval,despawn_seconds)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(guild_id) DO UPDATE SET enabled=excluded.enabled,
            spawn_channel_id=excluded.spawn_channel_id,level_channel_id=excluded.level_channel_id,
            spawn_interval=excluded.spawn_interval,despawn_seconds=excluded.despawn_seconds
        """, (guild_id, current["enabled"], current["spawn_channel_id"],
              current["level_channel_id"], current["spawn_interval"], current["despawn_seconds"]))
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


async def spawn_wild(guild_id: int, pokemon_name: str, pokemon_id: int, sprite_url: str, despawn_seconds: int):
    now = time.time()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO pokemon_wild(guild_id,pokemon_name,pokemon_id,sprite_url,spawned_at,expires_at)
            VALUES(?,?,?,?,?,?)
            ON CONFLICT(guild_id) DO UPDATE SET pokemon_name=excluded.pokemon_name,
            pokemon_id=excluded.pokemon_id,sprite_url=excluded.sprite_url,
            spawned_at=excluded.spawned_at,expires_at=excluded.expires_at
        """, (guild_id, pokemon_name, pokemon_id, sprite_url, now, now + despawn_seconds))
        await db.commit()


async def clear_wild(guild_id: int, pokemon_name: Optional[str] = None) -> bool:
    """Remove the guild's current wild spawn, optionally only if its species matches."""
    async with aiosqlite.connect(DB_PATH) as db:
        if pokemon_name is None:
            cur = await db.execute("DELETE FROM pokemon_wild WHERE guild_id=?", (guild_id,))
        else:
            cur = await db.execute(
                "DELETE FROM pokemon_wild WHERE guild_id=? AND pokemon_name=?",
                (guild_id, pokemon_name),
            )
        await db.commit()
        return cur.rowcount > 0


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
            raise PermissionError("Start your journey first with C.start and choose a starter Pokémon. 🌱")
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
    embed.set_footer(text="♡ CUTIE Pokémon • Tap 🎀 Catch below • Gotta catch 'em all! ♡")
    return embed


class StarterView(discord.ui.View):
    def __init__(self, guild_id: int, user_id: int):
        super().__init__(timeout=180)
        self.guild_id, self.user_id = guild_id, user_id

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("This starter selection belongs to the trainer who started it. 🌱", ephemeral=True)
            return False
        return True

    async def select(self, interaction: discord.Interaction, name: str):
        pokemon_id = STARTER_CHOICES[name]
        ok = await choose_starter(self.guild_id, self.user_id, name.title(), pokemon_id)
        if not ok:
            await interaction.response.edit_message(content="Your Pokémon journey has already started! Use C.pokemon to view your collection.", embed=None, view=None)
            return
        sprite = ANIMATED_SPRITE.format(pokemon_id=pokemon_id)
        embed = pokemon_embed(name.title(), sprite, f"**{discord.utils.escape_markdown(interaction.user.display_name)}**, your journey begins with **{name.title()}**!\n\nUse C.catch when a wild Pokémon appears, and C.battle @member to challenge another trainer.", "🎉 Starter chosen!")
        await interaction.response.edit_message(embed=embed, content=None, view=None)

    @discord.ui.button(label="Bulbasaur", emoji="🌱", style=discord.ButtonStyle.success)
    async def bulbasaur(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.select(interaction, "bulbasaur")

    @discord.ui.button(label="Charmander", emoji="🔥", style=discord.ButtonStyle.danger)
    async def charmander(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.select(interaction, "charmander")

    @discord.ui.button(label="Squirtle", emoji="💧", style=discord.ButtonStyle.primary)
    async def squirtle(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.select(interaction, "squirtle")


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


def pokemon_name_matches(wild: Optional[dict], submitted_name: str) -> bool:
    """Validate a trainer's typed species name without consuming the spawn."""
    return bool(
        wild
        and wild.get("expires_at", 0) > time.time()
        and str(wild.get("pokemon_name", "")).casefold() == submitted_name.strip().casefold()
    )


class PokemonCatchModal(discord.ui.Modal, title="🎀 Catch Pokémon"):
    pokemon_name = discord.ui.TextInput(
        label="Pokémon name",
        placeholder="Type the Pokémon's name here",
        min_length=1,
        max_length=40,
        required=True,
    )

    def __init__(self, guild_id: int, posted_species_id: Optional[int] = None):
        super().__init__()
        self.guild_id = guild_id
        self.posted_species_id = posted_species_id

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.guild or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("This Pokémon card belongs to a different server. 🌿", ephemeral=True)

        active_wild = await get_wild(self.guild_id)
        if not active_wild or active_wild["expires_at"] <= time.time():
            return await interaction.response.send_message("No wild Pokémon is available now. It may have escaped. 🌱", ephemeral=True)

        if self.posted_species_id is not None and self.posted_species_id != active_wild["pokemon_id"]:
            return await interaction.response.send_message("This Pokémon card is from an older spawn. Catch the newest wild Pokémon card instead! 🌿", ephemeral=True)

        submitted_name = self.pokemon_name.value.strip()
        if not pokemon_name_matches(active_wild, submitted_name):
            return await interaction.response.send_message("That name doesn't match the wild Pokémon. Check the card and try again! 🌱", ephemeral=True)

        try:
            wild = await catch_wild(self.guild_id, interaction.user.id, submitted_name)
        except PermissionError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)

        if not wild:
            return await interaction.response.send_message("Someone already caught this Pokémon, or it escaped! 🌱", ephemeral=True)

        embed = pokemon_embed(
            wild["pokemon_name"], wild["sprite_url"],
            f"🎉 **{discord.utils.escape_markdown(interaction.user.display_name)}** caught **{wild['pokemon_name']}**!\\n\\nAdded to your collection at Level 1. 💗",
            f"🎉 {wild['pokemon_name']} caught!",
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


class WildCatchView(discord.ui.View):
    """Persistent name-entry catch button; resolves active spawn after restarts."""
    def __init__(self, guild_id: int = 0, pokemon_name: str = ""):
        super().__init__(timeout=None)
        self.guild_id = guild_id
        self.pokemon_name = pokemon_name

        button = discord.ui.Button(
            label="Catch",
            emoji="🎀",
            style=discord.ButtonStyle.success,
            custom_id="pokemon_catch_active_spawn",
        )
        button.callback = self.catch_button
        self.add_item(button)

    async def catch_button(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message("This wild Pokémon belongs to a server. 🌿", ephemeral=True)

        posted_species_id = None
        if interaction.message.embeds:
            image_url = interaction.message.embeds[0].image.url or ""
            match = re.search(r"/official-artwork/(\\d+)\\.png$", image_url)
            if not match:
                match = re.search(r"/(\\d+)\\.(?:gif|png)$", image_url)
            if match:
                posted_species_id = int(match.group(1))

        active_wild = await get_wild(interaction.guild_id)
        if not active_wild or active_wild["expires_at"] <= time.time():
            for item in self.children:
                item.disabled = True
            try:
                await interaction.message.edit(view=self)
            except discord.HTTPException:
                pass
            return await interaction.response.send_message("No wild Pokémon is available now. It may have escaped. 🌱", ephemeral=True)

        if posted_species_id is not None and posted_species_id != active_wild["pokemon_id"]:
            for item in self.children:
                item.disabled = True
            try:
                await interaction.message.edit(view=self)
            except discord.HTTPException:
                pass
            return await interaction.response.send_message("This Pokémon card is from an older spawn. Catch the newest wild Pokémon card instead! 🌿", ephemeral=True)

        await interaction.response.send_modal(PokemonCatchModal(interaction.guild_id, posted_species_id))


class PokemonTestPanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is required for Pokémon tests. 🎀", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Run Setup Checks", emoji="🔍", style=discord.ButtonStyle.primary, row=0)
    async def run_checks(self, interaction: discord.Interaction, button: discord.ui.Button):
        config = await get_config(self.guild_id)
        lines = []
        passed = 0
        total = 0

        def add_check(ok: bool, label: str, detail: str = ""):
            nonlocal passed, total
            total += 1
            passed += int(ok)
            lines.append(f"{'✅' if ok else '❌'} **{label}**{f' — {detail}' if detail else ''}")

        add_check(bool(config.get("spawn_channel_id")), "Spawn channel selected")
        channel = interaction.guild.get_channel(config.get("spawn_channel_id")) if config.get("spawn_channel_id") else None
        add_check(isinstance(channel, discord.TextChannel), "Spawn channel exists and is text")
        bot_member = interaction.guild.me
        perms = channel.permissions_for(bot_member) if isinstance(channel, discord.TextChannel) and bot_member else None
        add_check(bool(perms and perms.view_channel), "Bot can view spawn channel")
        add_check(bool(perms and perms.send_messages), "Bot can send messages")
        add_check(bool(perms and perms.embed_links), "Bot can embed Pokémon cards")
        add_check(bool(config.get("enabled")), "Automatic spawning enabled", "Turn it on in the control panel" if not config.get("enabled") else "Ready")
        try:
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute("SELECT 1")
            add_check(True, "Pokémon database reachable")
        except (aiosqlite.Error, OSError):
            log.exception("Pokémon test panel database check failed")
            add_check(False, "Pokémon database reachable")
        wild = await get_wild(self.guild_id)
        active_wild = bool(wild and wild.get("expires_at", 0) > time.time())
        add_check(not wild or "expires_at" in wild, "Wild spawn state readable", "A live wild Pokémon is active" if active_wild else "No active spawn")
        embed = discord.Embed(
            title="🧪 CUTIE Pokémon • Setup Test Results",
            description="\n".join(lines) + f"\n\n**Checks passed:** {passed}/{total}",
            color=discord.Color(0xB9E6D3 if passed == total else 0xF4B8D7),
        )
        embed.set_footer(text="Diagnostic only • No game data changed ♡")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Send Test Preview", emoji="🪄", style=discord.ButtonStyle.success, row=0)
    async def send_preview(self, interaction: discord.Interaction, button: discord.ui.Button):
        config = await get_config(self.guild_id)
        channel = interaction.guild.get_channel(config.get("spawn_channel_id")) if config.get("spawn_channel_id") else None
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("Choose a valid text spawn channel first. 🌱", ephemeral=True)
        bot_member = interaction.guild.me
        perms = channel.permissions_for(bot_member) if bot_member else None
        if not (perms and perms.view_channel and perms.send_messages and perms.embed_links):
            return await interaction.response.send_message("CUTIE needs View Channel, Send Messages and Embed Links permissions in the spawn channel. 🔧", ephemeral=True)
        preview = pokemon_embed(
            "Pikachu",
            STATIC_SPRITE.format(pokemon_id=25),
            "💞 **Catch:** `C.catch`\n*Test preview only — this is not a live wild spawn and cannot be caught.*",
            title="୨୧ A wild Pokémon appeared! 🌿",
            type_label="⚡ Electric",
            stage="Stage 1 • Basic",
        )
        preview.set_footer(text="🧪 TEST PREVIEW • No Pokémon saved to the game database ♡")
        try:
            await channel.send(embed=preview)
        except discord.HTTPException:
            log.exception("Pokémon test preview failed in guild %s", self.guild_id)
            return await interaction.response.send_message("Could not send the preview. Check CUTIE's channel permissions and host logs. ⚠️", ephemeral=True)
        await interaction.response.send_message(f"✅ Test preview sent to {channel.mention}. It did not create a catchable spawn or change game data. 💗", ephemeral=True)


class PokemonPanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is required for Pokémon setup. 🎀", ephemeral=True)
            return False
        return True

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="Choose wild Pokémon spawn channel", channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=0)
    async def spawn_channel(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        channel = select.values[0]
        await save_config(self.guild_id, spawn_channel_id=channel.id)
        await animate_interaction_success(interaction, "Pokémon Spawn Channel Saved!", f"Wild Pokémon will appear in {channel.mention}. 🌿", 0xA7D8F4, "📍  ✧  🌿  ✧  💗")

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="Choose Pokémon level-up channel", channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=1)
    async def level_channel(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        channel = select.values[0]
        await save_config(self.guild_id, level_channel_id=channel.id)
        await animate_interaction_success(interaction, "Level-Up Channel Saved!", f"Level-up notices will be sent to {channel.mention}. ✨", 0xA7D8F4, "📍  ✧  ⭐  ✧  💗")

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

    @discord.ui.button(label="Pokémon Test Panel", emoji="🧪", style=discord.ButtonStyle.secondary, row=4)
    async def test_panel(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = discord.Embed(
            title="🧪 CUTIE Pokémon • Test Center",
            description=(
                "Run setup/permission/database checks, or send a safe card preview to your configured spawn channel.\n\n"
                "**Setup Checks** will not change game data.\n"
                "**Test Preview** sends a non-catchable sample card and does not save a wild Pokémon."
            ),
            color=discord.Color(0xA7D8F4),
        )
        embed.set_footer(text="Admin diagnostics • CUTIE Pokémon ♡")
        await interaction.response.send_message(embed=embed, view=PokemonTestPanel(self.guild_id), ephemeral=True)


async def send_leaderboard(interaction: discord.Interaction):
    rows = await leaderboard(interaction.guild.id)
    embed = discord.Embed(title="🏆 Pokémon Trainer Leaderboard", color=discord.Color(0xF4B8D7))
    if not rows:
        embed.description = "No trainers yet. Use C.start to begin your journey! 🌱"
    else:
        lines = []
        for rank, row in enumerate(rows, 1):
            member = interaction.guild.get_member(row["user_id"])
            name = member.display_name if member else f"Trainer {row['user_id']}"
            lines.append(f"**{rank}. {discord.utils.escape_markdown(name)}** — highest Lv. {row['highest_level']} • Power {row['highest_power']} • caught {row['caught_count']} • total levels {row['total_levels']}")
        embed.description = "\n".join(lines)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@app_commands.command(name="pokemon", description="Open CUTIE Pokémon game control panel")
@app_commands.guild_only()
async def pokemon_panel(interaction: discord.Interaction):
    if not interaction.guild or not interaction.user.guild_permissions.manage_guild:
        return await interaction.response.send_message("Manage Server permission is required for this panel. 🎀", ephemeral=True)
    config = await get_config(interaction.guild.id)
    spawn_channel = interaction.guild.get_channel(config.get("spawn_channel_id"))
    level_channel = interaction.guild.get_channel(config.get("level_channel_id"))
    embed = discord.Embed(
        title="🌿 CUTIE Pokémon • Control Panel",
        description=(
            "Configure wild spawns, timer, level-up notices and leaderboard.\n\n"
            f"**Spawn channel:** {spawn_channel.mention if spawn_channel else 'Not set'}\n"
            f"**Level channel:** {level_channel.mention if level_channel else 'Not set'}\n"
            f"**Auto spawn:** {'ON 🟢' if config['enabled'] else 'OFF ⚪'}\n"
            f"**Spawn interval:** {config['spawn_interval']//60} minutes\n"
            f"**Wild Pokémon expires:** {config['despawn_seconds']//60} minutes"
        ),
        color=discord.Color(0xA7D8F4),
    )
    embed.set_footer(text="Admin panel • CUTIE Pokémon ♡")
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
        self.bot.tree.add_command(pokemon_panel)
        self.bot.tree.add_command(pokemon_leaderboard)
        # Explicit wrapper callbacks give discord.py a clean command signature.
        # Passing bound methods directly can confuse signature inspection on some versions.
        async def catch(ctx: commands.Context):
            await self.catch_command(ctx)

        async def cstart(ctx: commands.Context):
            await self.start_command(ctx)

        async def pokemon(ctx: commands.Context):
            await self.collection_command(ctx)

        async def battle(ctx: commands.Context, opponent: Optional[discord.Member] = None):
            await self.battle_command(ctx, opponent=opponent)

        self.bot.add_command(commands.Command(catch, name="catch"))
        self.bot.add_command(commands.Command(cstart, name="cstart"))
        self.bot.add_command(commands.Command(pokemon, name="pokemon"))
        self.bot.add_command(commands.Command(battle, name="battle"))
        if self.spawn_task is None or self.spawn_task.done():
            self.spawn_task = asyncio.create_task(self.spawn_loop())

    async def catch_command(self, ctx: commands.Context):
        if not ctx.guild:
            return await ctx.send("Pokémon catching works inside a server only. 🌿")
        current = await get_wild(ctx.guild.id)
        if not current or current["expires_at"] <= time.time():
            return await ctx.send("No wild Pokémon is here right now. Wait for the next spawn in the spawn channel! 🌱")
        try:
            wild = await catch_wild(ctx.guild.id, ctx.author.id, current["pokemon_name"])
        except PermissionError as exc:
            return await ctx.send(str(exc))
        if not wild:
            current = await get_wild(ctx.guild.id)
            if current and current["expires_at"] > time.time():
                return await ctx.send("Someone already caught this Pokémon, or it escaped! 🌱")
            return await ctx.send("No wild Pokémon is here right now. Wait for the next spawn in the spawn channel! 🌱")
        embed = pokemon_embed(wild["pokemon_name"], wild["sprite_url"], f"**{discord.utils.escape_markdown(ctx.author.display_name)}** caught **{wild['pokemon_name']}**!\n\n🎉 Added to your collection at Level 1.", f"🎉 {wild['pokemon_name']} caught!")
        await animate_prefix_success(ctx, "Pokémon Caught! 🎉", f"**{discord.utils.escape_markdown(ctx.author.display_name)}** caught **{wild['pokemon_name']}** and added it to their collection! 💗", 0xA7D8F4, "🎉  ✧  🌿  ✧  🎒", final_embed=embed)

    async def start_command(self, ctx: commands.Context):
        if not ctx.guild:
            return await ctx.send("Start your Pokémon journey inside a server. 🌱")
        profile = await get_profile(ctx.guild.id, ctx.author.id)
        if profile.get("started"):
            return await ctx.send("Your Pokémon journey already started! Use C.pokemon to see your collection. 🎀")
        embed = discord.Embed(
            title="🌿 CUTIE Pokémon • Trainer Rules",
            description="Welcome, Trainer!\n\n• Choose one starter Pokémon below.\n• Wild Pokémon spawn in the configured server channel.\n• Catch them with C.catch or the Catch button before they disappear.\n• Battle other trainers with C.battle @member.\n• Pokémon gain levels and strength from battles.\n• Be kind, play fair, and have fun! 💗\n\n**Choose your first Pokémon:**",
            color=discord.Color(0xA7D8F4),
        )
        await ctx.send(embed=embed, view=StarterView(ctx.guild.id, ctx.author.id))

    async def collection_command(self, ctx: commands.Context):
        if not ctx.guild:
            return await ctx.send("Use this inside a server. 🌿")
        profile = await get_profile(ctx.guild.id, ctx.author.id)
        if not profile.get("started"):
            return await ctx.send("Start first with C.start and choose your starter Pokémon! 🌱")
        collection = await get_collection(ctx.guild.id, ctx.author.id)
        embed = discord.Embed(title=f"🎒 {discord.utils.escape_markdown(ctx.author.display_name)} • Pokémon Collection", color=discord.Color(0xA7D8F4))
        if not collection:
            embed.description = "Your collection is empty. Catch a wild Pokémon to begin!"
        else:
            embed.description = "\n".join(f"**{p['pokemon_name']}** — Level {p['level']} • Power {pokemon_power(p)} • {'Starter' if p['is_starter'] else 'Caught'}" for p in collection[:20])
            embed.set_footer(text=f"Pokémon owned: {len(collection)} • CUTIE Pokémon ♡")
            embed.set_thumbnail(url=ANIMATED_SPRITE.format(pokemon_id=collection[0]["pokemon_id"]))
        await ctx.send(embed=embed)

    async def battle_command(self, ctx: commands.Context, opponent: Optional[discord.Member] = None):
        if not ctx.guild:
            return await ctx.send("Trainer battles work inside a server only. ⚔️")
        if not opponent or opponent.bot or opponent.id == ctx.author.id:
            return await ctx.send("Challenge another trainer with C.battle @member. ⚔️")
        challenger = await get_collection(ctx.guild.id, ctx.author.id)
        defender = await get_collection(ctx.guild.id, opponent.id)
        if not challenger or not defender:
            return await ctx.send("Both trainers need to start with C.start and own at least one Pokémon.")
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
                        "💞 **Tap the 🎀 Catch button below, then type this Pokémon name!**\n"
                        "*Quick, before it escapes! ⏳*"
                    )
                    embed = pokemon_embed(
                        pokemon["name"], pokemon["sprite"], message,
                        type_label=pokemon.get("type_label", "🔹 Unknown"),
                        stage=pokemon.get("stage", "Stage 1 • Basic"),
                        title="୨୧ A wild Pokémon appeared! 🌿",
                    )
                    # Save the wild spawn BEFORE publishing its catch button so an
                    # instant click can never race the database write.
                    await spawn_wild(guild.id, pokemon["name"], pokemon["id"], pokemon["sprite"], config["despawn_seconds"])
                    try:
                        await channel.send(embed=embed, view=WildCatchView(guild.id, pokemon["name"]))
                    except discord.HTTPException:
                        log.exception("Pokémon spawn message failed for guild %s; rolling back pending wild spawn", guild.id)
                        await clear_wild(guild.id, pokemon["name"])
                        continue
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
    # Register the persistent catch-button custom ID once at startup. Discord can
    # then route clicks on already-posted wild Pokémon cards after a host restart.
    bot.add_view(WildCatchView())
    await game.setup()
