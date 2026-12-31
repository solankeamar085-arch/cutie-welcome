"""LOVE Anime Card collection: timed anime-character spawns and button/modal collecting."""
import asyncio
import logging
import random
import time

import aiohttp
import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import DB_PATH, DATA_DIR
from success_messages import animate_interaction_success

log = logging.getLogger("cutie.anime_cards")
PINK = discord.Color(0xF4B8D7)
SPAWN_INTERVALS = {
    "30 minutes": 1800, "1 hour": 3600, "2 hours": 7200,
    "3 hours": 10800, "6 hours": 21600,
}
# Broad starter roster. Add more names over time; the feature supports all anime
# characters through the modal's exact-name validation against the current spawn.
# Curated offline roster across popular anime; not an exhaustive catalogue.
CHARACTERS = [
    ("Naruto Uzumaki", "Naruto"), ("Sasuke Uchiha", "Naruto"), ("Sakura Haruno", "Naruto"),
    ("Kakashi Hatake", "Naruto"), ("Hinata Hyuga", "Naruto"), ("Shikamaru Nara", "Naruto"),
    ("Itachi Uchiha", "Naruto"), ("Gaara", "Naruto"),
    ("Monkey D. Luffy", "One Piece"), ("Roronoa Zoro", "One Piece"), ("Nami", "One Piece"),
    ("Sanji", "One Piece"), ("Usopp", "One Piece"), ("Tony Tony Chopper", "One Piece"),
    ("Nico Robin", "One Piece"), ("Trafalgar D. Water Law", "One Piece"),
    ("Goku", "Dragon Ball"), ("Vegeta", "Dragon Ball"), ("Gohan", "Dragon Ball"),
    ("Piccolo", "Dragon Ball"), ("Bulma", "Dragon Ball"), ("Trunks", "Dragon Ball"),
    ("Tanjiro Kamado", "Demon Slayer"), ("Nezuko Kamado", "Demon Slayer"),
    ("Zenitsu Agatsuma", "Demon Slayer"), ("Giyu Tomioka", "Demon Slayer"),
    ("Shinobu Kocho", "Demon Slayer"), ("Mitsuri Kanroji", "Demon Slayer"),
    ("Kyojuro Rengoku", "Demon Slayer"), ("Inosuke Hashibira", "Demon Slayer"),
    ("Izuku Midoriya", "My Hero Academia"), ("Katsuki Bakugo", "My Hero Academia"),
    ("Shoto Todoroki", "My Hero Academia"), ("Ochaco Uraraka", "My Hero Academia"),
    ("All Might", "My Hero Academia"), ("Eijiro Kirishima", "My Hero Academia"),
    ("Tomura Shigaraki", "My Hero Academia"), ("Himiko Toga", "My Hero Academia"),
    ("Sailor Moon", "Sailor Moon"), ("Usagi Tsukino", "Sailor Moon"), ("Ami Mizuno", "Sailor Moon"),
    ("Rei Hino", "Sailor Moon"), ("Anya Forger", "Spy x Family"), ("Loid Forger", "Spy x Family"),
    ("Yor Forger", "Spy x Family"), ("Bond Forger", "Spy x Family"),
    ("Gojo Satoru", "Jujutsu Kaisen"), ("Yuji Itadori", "Jujutsu Kaisen"),
    ("Megumi Fushiguro", "Jujutsu Kaisen"), ("Nobara Kugisaki", "Jujutsu Kaisen"),
    ("Yuta Okkotsu", "Jujutsu Kaisen"), ("Maki Zenin", "Jujutsu Kaisen"),
    ("Kento Nanami", "Jujutsu Kaisen"), ("Suguru Geto", "Jujutsu Kaisen"),
    ("Mikasa Ackerman", "Attack on Titan"), ("Eren Yeager", "Attack on Titan"),
    ("Levi Ackerman", "Attack on Titan"), ("Armin Arlert", "Attack on Titan"),
    ("Historia Reiss", "Attack on Titan"), ("Sasha Blouse", "Attack on Titan"),
    ("Light Yagami", "Death Note"), ("L", "Death Note"), ("Misa Amane", "Death Note"),
    ("Ryuk", "Death Note"), ("Edward Elric", "Fullmetal Alchemist"),
    ("Winry Rockbell", "Fullmetal Alchemist"), ("Alphonse Elric", "Fullmetal Alchemist"),
    ("Roy Mustang", "Fullmetal Alchemist"), ("Rem", "Re:Zero"), ("Emilia", "Re:Zero"),
    ("Subaru Natsuki", "Re:Zero"), ("Ram", "Re:Zero"),
    ("Rimuru Tempest", "That Time I Got Reincarnated as a Slime"),
    ("Shuna", "That Time I Got Reincarnated as a Slime"),
    ("Violet Evergarden", "Violet Evergarden"), ("Gilbert Bougainvillea", "Violet Evergarden"),
    ("Zero Two", "Darling in the Franxx"), ("Hiro", "Darling in the Franxx"),
    ("Haruhi Fujioka", "Ouran High School Host Club"), ("Tamaki Suoh", "Ouran High School Host Club"),
    ("Tohru Honda", "Fruits Basket"), ("Kyo Sohma", "Fruits Basket"), ("Yuki Sohma", "Fruits Basket"),
    ("Shigure Sohma", "Fruits Basket"), ("Power", "Chainsaw Man"), ("Denji", "Chainsaw Man"),
    ("Makima", "Chainsaw Man"), ("Aki Hayakawa", "Chainsaw Man"),
    ("Saitama", "One Punch Man"), ("Genos", "One Punch Man"), ("Tatsumaki", "One Punch Man"),
    ("King", "One Punch Man"), ("Kageyama Tobio", "Haikyu!!"), ("Shoyo Hinata", "Haikyu!!"),
    ("Kei Tsukishima", "Haikyu!!"), ("Toru Oikawa", "Haikyu!!"),
    ("Senku Ishigami", "Dr. Stone"), ("Kohaku", "Dr. Stone"), ("Taiju Oki", "Dr. Stone"),
    ("Gen Asagiri", "Dr. Stone"), ("Shinra Kusakabe", "Fire Force"), ("Arthur Boyle", "Fire Force"),
    ("Maki Oze", "Fire Force"), ("Tamaki Kotatsu", "Fire Force"), ("Yato", "Noragami"),
    ("Hiyori Iki", "Noragami"), ("Yukine", "Noragami"), ("Kanao Tsuyuri", "Demon Slayer"),
]
DB_LOCK = asyncio.Lock()
# Keep scheduler and manual Test Spawn from posting overlapping cards per guild.
SPAWN_LOCKS = {}


async def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS anime_guild_config (
            guild_id INTEGER PRIMARY KEY, spawn_channel_id INTEGER,
            leaderboard_channel_id INTEGER, interval_seconds INTEGER NOT NULL DEFAULT 7200,
            enabled INTEGER NOT NULL DEFAULT 0, next_spawn_at REAL NOT NULL DEFAULT 0,
            leaderboard_message_id INTEGER, catch_log_channel_id INTEGER,
            weekly_leaderboard_channel_id INTEGER, weekly_leaderboard_next_at REAL NOT NULL DEFAULT 0
        )""")
        await db.execute("""CREATE TABLE IF NOT EXISTS anime_active_spawn (
            guild_id INTEGER PRIMARY KEY, character_name TEXT NOT NULL,
            anime_title TEXT NOT NULL, gif_url TEXT, spawned_at REAL NOT NULL,
            expires_at REAL NOT NULL, message_id INTEGER, channel_id INTEGER
        )""")
        await db.execute("""CREATE TABLE IF NOT EXISTS anime_collection (
            guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            character_name TEXT NOT NULL, anime_title TEXT NOT NULL,
            collected_at REAL NOT NULL, count INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY(guild_id, user_id, character_name)
        )""")
        await db.execute("""CREATE TABLE IF NOT EXISTS anime_character_art_cache (
            character_name TEXT PRIMARY KEY, image_url TEXT NOT NULL,
            updated_at REAL NOT NULL
        )""")
        columns = await (await db.execute("PRAGMA table_info(anime_guild_config)")).fetchall()
        if "leaderboard_message_id" not in {column[1] for column in columns}:
            await db.execute("ALTER TABLE anime_guild_config ADD COLUMN leaderboard_message_id INTEGER")
        if "catch_log_channel_id" not in {column[1] for column in columns}:
            await db.execute("ALTER TABLE anime_guild_config ADD COLUMN catch_log_channel_id INTEGER")
        if "weekly_leaderboard_next_at" not in {column[1] for column in columns}:
            await db.execute("ALTER TABLE anime_guild_config ADD COLUMN weekly_leaderboard_next_at REAL NOT NULL DEFAULT 0")
        if "weekly_leaderboard_channel_id" not in {column[1] for column in columns}:
            await db.execute("ALTER TABLE anime_guild_config ADD COLUMN weekly_leaderboard_channel_id INTEGER")
        await db.execute("""CREATE TABLE IF NOT EXISTS anime_spawn_claims (
            guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL, claimed_at REAL NOT NULL,
            PRIMARY KEY(guild_id, user_id, message_id)
        )""")
        await db.commit()


async def get_config(guild_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM anime_guild_config WHERE guild_id=?", (guild_id,))
        row = await cur.fetchone()
    if row:
        return dict(row)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO anime_guild_config(guild_id) VALUES(?)", (guild_id,))
        await db.commit()
    return {"guild_id": guild_id, "spawn_channel_id": None, "leaderboard_channel_id": None,
            "interval_seconds": 7200, "enabled": 0, "next_spawn_at": 0, "leaderboard_message_id": None, "catch_log_channel_id": None, "weekly_leaderboard_channel_id": None, "weekly_leaderboard_next_at": 0}


async def update_config(guild_id, **values):
    allowed = {"spawn_channel_id", "leaderboard_channel_id", "catch_log_channel_id", "weekly_leaderboard_channel_id", "weekly_leaderboard_next_at", "interval_seconds", "enabled", "next_spawn_at", "leaderboard_message_id"}
    values = {k: v for k, v in values.items() if k in allowed}
    await get_config(guild_id)
    if not values:
        return
    sql = ", ".join(f"{key}=?" for key in values)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"UPDATE anime_guild_config SET {sql} WHERE guild_id=?",
                         (*values.values(), guild_id))
        await db.commit()


async def fetch_character_art(character_name):
    """Return exact-character artwork, preferring persistent cache before APIs."""
    wanted = " ".join(character_name.casefold().split())

    # Reuse a verified URL across spawns/restarts so external APIs aren't called
    # every time a character appears. Cache contains only exact name matches.
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT image_url FROM anime_character_art_cache WHERE character_name=?",
            (wanted,),
        )
        row = await cur.fetchone()
    if row and row[0] and row[0].startswith("https://"):
        return row[0]

    timeout = aiohttp.ClientTimeout(total=9, connect=4, sock_connect=4, sock_read=6)
    try:
        # Identify LOVE clearly to public APIs and request JSON responses.
        headers = {"User-Agent": "LOVE Discord Bot/1.0 (anime card artwork)", "Accept": "application/json"}
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            # Jikan lookup: accept exact canonical name, nickname or kanji only.
            try:
                async with session.get(
                    "https://api.jikan.moe/v4/characters",
                    params={"q": character_name, "limit": 8},
                ) as response:
                    if response.status == 200:
                        data = await response.json()
                        for item in data.get("data", []):
                            names = [item.get("name", ""), item.get("name_kanji", "")]
                            names.extend(item.get("nicknames", []) or [])
                            if any(
                                " ".join(str(n).casefold().split()) == wanted
                                for n in names if n
                            ):
                                images = item.get("images", {}).get("jpg", {})
                                image_url = images.get("large_image_url") or images.get("image_url")
                                if image_url and image_url.startswith("https://"):
                                    async with aiosqlite.connect(DB_PATH) as db:
                                        await db.execute(
                                            "INSERT OR REPLACE INTO anime_character_art_cache "
                                            "(character_name,image_url,updated_at) VALUES(?,?,?)",
                                            (wanted, image_url, time.time()),
                                        )
                                        await db.commit()
                                    return image_url
                    else:
                        log.info("Jikan artwork lookup unavailable (HTTP %s); trying AniList.", response.status)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                log.warning("Jikan art lookup failed/timed out; trying AniList.")

            # AniList fallback; validate canonical and alternative names before
            # accepting its image, preventing unrelated search-result portraits.
            try:
                query = """
                query ($search: String) {
                  Character(search: $search) {
                    name { full alternative }
                    image { large }
                  }
                }
                """
                async with session.post(
                    "https://graphql.anilist.co",
                    json={"query": query, "variables": {"search": character_name}},
                ) as response:
                    if response.status == 200:
                        data = await response.json()
                        character = data.get("data", {}).get("Character") or {}
                        names = [character.get("name", {}).get("full", "")]
                        names.extend(character.get("name", {}).get("alternative", []) or [])
                        if any(
                            " ".join(str(n).casefold().split()) == wanted
                            for n in names if n
                        ):
                            image_url = character.get("image", {}).get("large")
                            if image_url and image_url.startswith("https://"):
                                async with aiosqlite.connect(DB_PATH) as db:
                                    await db.execute(
                                        "INSERT OR REPLACE INTO anime_character_art_cache "
                                        "(character_name,image_url,updated_at) VALUES(?,?,?)",
                                        (wanted, image_url, time.time()),
                                    )
                                    await db.commit()
                                return image_url
                    else:
                        # Keep upstream 404/429/5xx failures from looking like a
                        # LOVE crash; spawn_card already handles missing art safely.
                        log.info("AniList artwork lookup unavailable (HTTP %s).", response.status)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                log.warning("AniList art lookup failed/timed out.")
    except (aiohttp.ClientError, asyncio.TimeoutError):
        log.warning("Anime art sources are unreachable right now.")
    return None


def build_spawn_embed(name, series, art_url=None):
    """Build a usable card even when public artwork APIs are unavailable."""
    embed = discord.Embed(
        title="✨ A wild Anime Character appeared! ✨",
        description=(
            "୨୧ A mysterious anime character appeared!\n\n"
            "💗 **Collect:** Tap the button and guess their name.\n"
            "⏳ Quick, before they disappear! ♡"
        ),
        color=PINK,
        timestamp=discord.utils.utcnow(),
    )
    if art_url and art_url.startswith("https://"):
        embed.add_field(name="Card", value="Mystery Character 🎴", inline=True)
        embed.set_image(url=art_url)
    else:
        embed.description = (
            "୨୧ A mysterious anime character appeared!\n\n"
            "💗 **Collect:** Tap the button and guess their name.\n"
            "🎴 Character artwork is temporarily unavailable, but the card is still active!\n"
            "⏳ Quick, before they disappear! ♡"
        )
        embed.add_field(name="Artwork", value="Temporarily unavailable • Spawn still active", inline=True)
    embed.set_footer(text="LOVE Anime Cards • Guess & collect ♡")
    return embed


def format_channel_setting(channel_id):
    """Display configured channel or a clear setup hint instead of <#None>."""
    return f"<#{channel_id}>" if channel_id else "Not set • choose Set Channels"


def is_spawn_due(next_spawn_at, now):
    """Treat an enabled guild with no saved schedule as due for its first spawn."""
    return not next_spawn_at or now >= next_spawn_at


async def spawn_card(bot, guild_id, test=False):
    """Serialize spawn attempts per guild to prevent overlapping card posts."""
    lock = SPAWN_LOCKS.setdefault(guild_id, asyncio.Lock())
    async with lock:
        return await _spawn_card_locked(bot, guild_id, test=test)


async def _spawn_card_locked(bot, guild_id, test=False):
    cfg = await get_config(guild_id)
    # A manual test card must not replace a currently live scheduled card.
    if test:
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute(
                "SELECT expires_at FROM anime_active_spawn WHERE guild_id=?",
                (guild_id,),
            )
            active = await cur.fetchone()
        if active and active[0] > time.time():
            return False, "A live Anime Card is already active. Wait for it to expire before testing another card. 🌸"
    channel_id = cfg.get("spawn_channel_id")
    channel = bot.get_channel(channel_id) if channel_id else None
    # Cache misses can happen after startup or reconnect; fetch the saved channel
    # rather than incorrectly treating a configured channel as missing.
    if channel_id and not isinstance(channel, discord.TextChannel):
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.HTTPException, discord.NotFound, discord.Forbidden):
            channel = None
    if not isinstance(channel, discord.TextChannel):
        return False, "Set a valid Anime Spawn Channel in /anime and check my channel permissions."
    name, series = random.choice(CHARACTERS)
    art_url = await fetch_character_art(name)
    embed = build_spawn_embed(name, series, art_url)
    view = SpawnCardView(guild_id, name, series, message_id=None)
    try:
        message = await channel.send(embed=embed, view=view)
    except discord.HTTPException:
        return False, "I couldn't post the anime card. Check my channel permissions."
    now = time.time()
    view.message_id = message.id
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("""INSERT INTO anime_active_spawn
                (guild_id,character_name,anime_title,gif_url,spawned_at,expires_at,message_id,channel_id)
                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(guild_id) DO UPDATE SET
                character_name=excluded.character_name,anime_title=excluded.anime_title,
                gif_url=excluded.gif_url,spawned_at=excluded.spawned_at,expires_at=excluded.expires_at,
                message_id=excluded.message_id,channel_id=excluded.channel_id""",
                (guild_id, name, series, art_url, now, now + cfg["interval_seconds"], message.id, channel.id))
            if not test:
                await db.execute(
                    "UPDATE anime_guild_config SET next_spawn_at=? WHERE guild_id=?",
                    (now + cfg["interval_seconds"], guild_id),
                )
            await db.commit()
    except aiosqlite.Error:
        log.exception("Anime spawn persistence failed for guild %s; removing posted card", guild_id)
        try:
            await message.delete()
        except discord.HTTPException:
            log.exception("Could not delete Anime card after database failure (guild %s, message %s)", guild_id, message.id)
        return False, "The anime card couldn't be saved. Please try again. 🌸"
    if test:
        return True, f"Test card posted in {channel.mention}."
    return True, "Anime card spawned."


async def claim_anime_card(guild_id: int, user_id: int, expected_name: str, anime_title: str, message_id: int):
    status = "expired"
    async with DB_LOCK:
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute("SELECT expires_at,message_id FROM anime_active_spawn WHERE guild_id=?", (guild_id,))
            row = await cur.fetchone()
            if row and row[0] >= time.time() and row[1] == message_id:
                try:
                    await db.execute("INSERT INTO anime_spawn_claims(guild_id,user_id,message_id,claimed_at) VALUES(?,?,?,?)",
                        (guild_id, user_id, message_id, time.time()))
                    await db.execute("""INSERT INTO anime_collection
                        (guild_id,user_id,character_name,anime_title,collected_at,count)
                        VALUES(?,?,?,?,?,1) ON CONFLICT(guild_id,user_id,character_name)
                        DO UPDATE SET count=count+1,collected_at=excluded.collected_at""",
                        (guild_id, user_id, expected_name, anime_title, time.time()))
                    await db.commit()
                    status = "claimed"
                except aiosqlite.IntegrityError:
                    status = "duplicate"
    return status


class SpawnCardView(discord.ui.View):
    def __init__(self, guild_id, name, series, message_id=None):
        super().__init__(timeout=None)
        self.guild_id, self.name, self.series, self.message_id = guild_id, name, series, message_id

    @discord.ui.button(label="Claim Card", emoji="💗", style=discord.ButtonStyle.primary, custom_id="anime:collect")
    async def collect(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or interaction.guild.id != self.guild_id:
            return await interaction.response.send_message("Use this inside the server where the card spawned. 🌸", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        status = await claim_anime_card(self.guild_id, interaction.user.id, self.name, self.series, self.message_id)
        if status == "expired":
            return await interaction.followup.send("This Anime Card has expired or been replaced. Wait for the next spawn! 🌸", ephemeral=True)
        if status == "duplicate":
            return await interaction.followup.send("You already claimed this Anime Card! 💗", ephemeral=True)
        await animate_interaction_success(interaction, f"{self.name} Claimed! 🎴",
            f"**{self.name}** — *{self.series}*\n\nAdded to your collection successfully! 💗",
            PINK, "🎴  ✧  🌸  ✧  💗", ephemeral=True)
        await log_anime_claim(interaction.client, self.guild_id, interaction.user, self.name, self.series)
        await post_leaderboard(interaction.client, self.guild_id)


class SpawnCardView(discord.ui.View):
    def __init__(self, guild_id, name, series, message_id=None):
        super().__init__(timeout=None)
        self.guild_id, self.name, self.series, self.message_id = guild_id, name, series, message_id

    @discord.ui.button(label="Collect Card", emoji="💗", style=discord.ButtonStyle.primary, custom_id="anime:collect")
    async def collect(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return await interaction.response.send_message("Use this inside a server.", ephemeral=True)
        # Reject expired/replaced cards before opening a modal; modal submission
        # repeats this check to protect against expiry while the modal is open.
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute(
                "SELECT expires_at,message_id FROM anime_active_spawn WHERE guild_id=?",
                (self.guild_id,),
            )
            active = await cur.fetchone()
        if not active or active[0] <= time.time() or active[1] != self.message_id:
            return await interaction.response.send_message(
                "This Anime Card has expired or been replaced. Wait for the next spawn! 🌸",
                ephemeral=True,
            )
        await interaction.response.send_modal(CollectAnimeModal(self.guild_id, self.name, self.series, self.message_id))


async def log_anime_claim(bot, guild_id, member, character_name, anime_title):
    cfg = await get_config(guild_id)
    channel_id = cfg.get("catch_log_channel_id")
    channel = bot.get_channel(channel_id) if channel_id else None
    if channel_id and not isinstance(channel, discord.TextChannel):
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.HTTPException, discord.NotFound, discord.Forbidden):
            channel = None
    if not isinstance(channel, discord.TextChannel):
        return
    embed = discord.Embed(title="🎴 Anime Card Claim Log", color=PINK,
        description=f"**Member:** {member.mention} ({discord.utils.escape_markdown(member.display_name)})\n**Card:** {discord.utils.escape_markdown(character_name)}\n**Anime:** {discord.utils.escape_markdown(anime_title)}",
        timestamp=discord.utils.utcnow())
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text="LOVE Anime Cards • Claim activity ♡")
    try:
        await channel.send(embed=embed)
    except discord.HTTPException:
        log.exception("Could not post Anime claim log in guild %s", guild_id)


class ChannelConfigView(discord.ui.View):
    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "Manage Server permission is required to change Anime Cards settings. 🌸",
                ephemeral=True,
            )
            return False
        return True

    def __init__(self, guild_id):
        super().__init__(timeout=180)
        self.guild_id = guild_id

    @discord.ui.select(cls=discord.ui.ChannelSelect, channel_types=[discord.ChannelType.text],
                       placeholder="🔎 Search Anime Spawn Channel", min_values=1, max_values=1, row=0)
    async def spawn_channel(self, interaction, select):
        channel = select.values[0]
        await update_config(self.guild_id, spawn_channel_id=channel.id)
        await animate_interaction_success(interaction, "Anime Spawn Channel Saved!", f"Anime cards will spawn in {channel.mention} 🌸", PINK, "📍  ✧  🎴  ✧  🌸")

    @discord.ui.select(cls=discord.ui.ChannelSelect, channel_types=[discord.ChannelType.text],
                       placeholder="🔎 Search Anime Leaderboard Channel", min_values=1, max_values=1, row=1)
    async def leaderboard_channel(self, interaction, select):
        channel = select.values[0]
        await update_config(self.guild_id, leaderboard_channel_id=channel.id)
        await animate_interaction_success(interaction, "Anime Leaderboard Channel Saved!", f"The Anime leaderboard will use {channel.mention} 🏆", PINK, "🏆  ✧  📚  ✧  💗")

    @discord.ui.select(cls=discord.ui.ChannelSelect, channel_types=[discord.ChannelType.text],
                       placeholder="🔎 Search Anime Claim Logs Channel", min_values=1, max_values=1, row=2)
    async def catch_log_channel(self, interaction, select):
        channel = select.values[0]
        await update_config(self.guild_id, catch_log_channel_id=channel.id)
        await animate_interaction_success(interaction, "Anime Claim Logs Saved!", f"Card claim reports will be sent to {channel.mention} 🌸", PINK, "🧾  ✧  🎴  ✧  💗")

    @discord.ui.select(cls=discord.ui.ChannelSelect, channel_types=[discord.ChannelType.text],
                       placeholder="🔎 Search Weekly Anime Top 10 Channel", min_values=1, max_values=1, row=3)
    async def weekly_leaderboard_channel(self, interaction, select):
        channel = select.values[0]
        await update_config(self.guild_id, weekly_leaderboard_channel_id=channel.id, weekly_leaderboard_next_at=time.time() + 7 * 86400)
        await animate_interaction_success(interaction, "Weekly Anime Top 10 Saved!", f"Weekly Anime Top 10 will post in {channel.mention} every 7 days. 🏆", PINK, "📅  ✧  🎴  ✧  💗")


class TimerConfigView(discord.ui.View):
    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "Manage Server permission is required to change Anime Cards settings. 🌸",
                ephemeral=True,
            )
            return False
        return True

    def __init__(self, guild_id):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        options = [discord.SelectOption(label=label, value=str(seconds))
                   for label, seconds in SPAWN_INTERVALS.items()]
        select = discord.ui.Select(placeholder="Choose spawn timer", options=options, min_values=1, max_values=1)
        select.callback = self.choose_timer
        self.add_item(select)

    async def choose_timer(self, interaction):
        seconds = int(interaction.data["values"][0])
        await update_config(self.guild_id, interval_seconds=seconds, next_spawn_at=time.time() + seconds)
        await animate_interaction_success(interaction, "Anime Spawn Timer Saved!", f"A new anime card will spawn every **{seconds // 60} minutes**. ♡", PINK, "⏱️  ✧  🎴  ✧  🌸")


class AnimePanelView(discord.ui.View):
    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "Manage Server permission is required to change Anime Cards settings. 🌸",
                ephemeral=True,
            )
            return False
        return True

    def __init__(self, guild_id):
        super().__init__(timeout=240)
        self.guild_id = guild_id

    @discord.ui.button(label="Set Channels", emoji="⚙️", row=0)
    async def channels(self, interaction, button):
        await interaction.response.send_message("Choose your anime channels below:", view=ChannelConfigView(self.guild_id), ephemeral=True)

    @discord.ui.button(label="Spawn Timer", emoji="⏱️", row=0)
    async def timer(self, interaction, button):
        await interaction.response.send_message("Choose how often a new anime card spawns:", view=TimerConfigView(self.guild_id), ephemeral=True)

    @discord.ui.button(label="Test Spawn", emoji="🎴", row=0)
    async def test_spawn(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        ok, msg = await spawn_card(interaction.client, self.guild_id, test=True)
        if ok:
            await animate_interaction_success(
                interaction, "Anime Test Card Posted! 🎴",
                f"{msg}\n\nThe test spawn completed successfully. 💗",
                PINK, "🎴  ✧  🌸  ✧  💗",
            )
        else:
            await interaction.followup.send(msg, ephemeral=True)

    @discord.ui.button(label="My Collection", emoji="📚", row=1)
    async def collection(self, interaction, button):
        await show_collection(interaction)

    @discord.ui.button(label="Leaderboard", emoji="🏆", row=1)
    async def leaderboard(self, interaction, button):
        await show_leaderboard(interaction)

    @discord.ui.button(label="Auto Spawn ON/OFF", emoji="🔄", row=1)
    async def toggle(self, interaction, button):
        cfg = await get_config(self.guild_id)
        enabled = not bool(cfg["enabled"])
        await update_config(self.guild_id, enabled=int(enabled), next_spawn_at=time.time() + cfg["interval_seconds"])
        await animate_interaction_success(interaction, "Anime Auto Spawn Updated!", f"Automatic anime spawning is now **{'ON' if enabled else 'OFF'}**. 🌸", PINK, "🔄  ✧  🌸  ✧  💗")


def format_member_collection(rows, max_chars=3500):
    """Format a member collection within Discord's embed description limit."""
    total = sum(int(row[2]) for row in rows)
    header = f"**Unique cards:** {len(rows)}\n**Total cards owned:** {total}\n\n"
    if not rows:
        return header + "This member has not collected any anime cards yet. ♡"
    lines = [f"🎴 **{name}** — *{series}* ×{count}" for name, series, count in rows]
    shown = []
    for line in lines[:35]:
        candidate = "\n".join(shown + [line])
        if len(header) + len(candidate) > max_chars:
            break
        shown.append(line)
    description = header + "\n".join(shown)
    if len(shown) < len(rows):
        note = f"\n\n… showing {len(shown)} of {len(rows)} cards."
        if len(description) + len(note) <= max_chars:
            description += note
    return description


async def show_collection(interaction):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""SELECT character_name,anime_title,count FROM anime_collection
            WHERE guild_id=? AND user_id=? ORDER BY collected_at DESC LIMIT 20""",
            (interaction.guild_id, interaction.user.id))
        rows = await cur.fetchall()
    embed = discord.Embed(title=f"📚 {interaction.user.display_name}'s Anime Collection",
                          color=PINK, timestamp=discord.utils.utcnow())
    embed.description = format_member_collection(rows)
    embed.set_footer(text="Showing your 20 most recently collected unique cards")
    await interaction.response.send_message(embed=embed, ephemeral=True)


async def show_leaderboard(interaction):
    await interaction.response.send_message(embed=await leaderboard_embed(interaction.guild_id), ephemeral=True)


async def leaderboard_embed(guild_id):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""SELECT user_id,COUNT(*),SUM(count) FROM anime_collection
            WHERE guild_id=? GROUP BY user_id ORDER BY COUNT(*) DESC,SUM(count) DESC LIMIT 10""", (guild_id,))
        rows = await cur.fetchall()
    embed = discord.Embed(title="🏆 Anime Card Leaderboard", color=PINK)
    embed.description = "\n".join(f"**#{i}** <@{uid}> — **{unique}** unique cards · {total} total"
                                   for i, (uid, unique, total) in enumerate(rows, 1)) or "No anime cards collected yet!"
    embed.set_footer(text="LOVE Anime Cards • Collect them all ♡")
    return embed


async def post_leaderboard(bot, guild_id):
    cfg = await get_config(guild_id)
    channel_id = cfg.get("leaderboard_channel_id")
    channel = bot.get_channel(channel_id) if channel_id else None
    # Recover the saved leaderboard channel if it is not in the client cache.
    if channel_id and not isinstance(channel, discord.TextChannel):
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.HTTPException, discord.NotFound, discord.Forbidden):
            channel = None
    if not isinstance(channel, discord.TextChannel):
        if channel_id:
            log.warning("Anime leaderboard channel %s is unavailable or not a text channel in guild %s", channel_id, guild_id)
        return
    embed = await leaderboard_embed(guild_id)
    saved_message_id = cfg.get("leaderboard_message_id")
    if saved_message_id:
        try:
            message = await channel.fetch_message(saved_message_id)
            await message.edit(embed=embed)
            return
        except discord.NotFound:
            log.info("Saved Anime leaderboard message was deleted; replacing it.")
        except (discord.Forbidden, discord.HTTPException):
            log.warning("Could not update Anime leaderboard in guild %s", guild_id)
            return
    try:
        message = await channel.send(embed=embed)
        await update_config(guild_id, leaderboard_message_id=message.id)
    except discord.HTTPException:
        log.warning("Could not post Anime leaderboard in guild %s", guild_id)


async def run_spawn_scheduler(bot, now=None):
    """Process due Anime Card spawns using the already-running bot instance.

    Do not import bot.py here: when the host launches bot.py as __main__,
    importing it by its module name executes its top-level bot.run() again
    and attempts asyncio.run() inside Discord's active event loop.
    """
    now = time.time() if now is None else now
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT guild_id,next_spawn_at,weekly_leaderboard_next_at,enabled FROM anime_guild_config WHERE enabled=1 OR weekly_leaderboard_next_at>0")
        due = await cur.fetchall()
    for guild_id, next_spawn_at, weekly_next_at, enabled in due:
        if weekly_next_at and weekly_next_at <= now:
            cfg = await get_config(guild_id)
            channel_id = cfg.get("weekly_leaderboard_channel_id")
            channel = bot.get_channel(channel_id) if channel_id else None
            if channel_id and not isinstance(channel, discord.TextChannel):
                try:
                    channel = await bot.fetch_channel(channel_id)
                except (discord.HTTPException, discord.NotFound, discord.Forbidden):
                    channel = None
            if isinstance(channel, discord.TextChannel):
                try:
                    await channel.send(embed=await leaderboard_embed(guild_id))
                    await update_config(guild_id, weekly_leaderboard_next_at=now + 7 * 86400)
                except discord.HTTPException:
                    log.exception("Anime weekly leaderboard post failed for guild %s", guild_id)
        if enabled and is_spawn_due(next_spawn_at, now):
            try:
                ok, message = await spawn_card(bot, guild_id)
                if not ok:
                    log.warning("Anime spawn skipped for guild %s: %s", guild_id, message)
                    await update_config(guild_id, next_spawn_at=now + 300)
            except Exception:
                log.exception("Anime scheduler failed for guild %s", guild_id)
                await update_config(guild_id, next_spawn_at=now + 300)


@tasks.loop(seconds=30)
async def spawn_scheduler(bot):
    # discord.py starts this task while setup_hook is running; wait for READY
    # before touching guild/channel state. Passing bot avoids importing bot.py
    # as a second module and constructing a second Discord client.
    await bot.wait_until_ready()
    try:
        await run_spawn_scheduler(bot)
    except Exception:
        log.exception("Anime scheduler pass failed; it will retry next tick.")


def register_commands(bot):
    @bot.command(name="collection", aliases=["animecollection"])
    async def member_anime_collection(ctx, member: discord.Member = None):
        """Show how many anime cards a member owns and list their collection."""
        if ctx.guild is None:
            return await ctx.reply("This command can only be used inside a server. 🌸")
        target = member or ctx.author
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute("""SELECT character_name,anime_title,count FROM anime_collection
                WHERE guild_id=? AND user_id=? ORDER BY count DESC,character_name COLLATE NOCASE ASC""",
                (ctx.guild.id, target.id))
            rows = await cur.fetchall()
        embed = discord.Embed(
            title=f"📚 {target.display_name}'s Anime Card Collection",
            description=format_member_collection(rows),
            color=PINK,
            timestamp=discord.utils.utcnow(),
        )
        if len(rows) > 35:
            embed.set_footer(text=f"Showing 35 of {len(rows)} unique cards • LOVE Anime Cards ♡")
        else:
            embed.set_footer(text="LOVE Anime Cards • Collect them all ♡")
        embed.set_thumbnail(url=target.display_avatar.url)
        await ctx.reply(embed=embed, mention_author=False)

    @bot.tree.command(name="anime", description="Open the Anime Cards control panel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def panel(interaction):
        cfg = await get_config(interaction.guild_id)
        embed = discord.Embed(
            title="୨୧ LOVE • ANIME CARDS",
            description=(
                "Collect anime characters from all kinds of anime—boys, girls and everyone! ✨\n\n"
                "Use the buttons to set spawn/leaderboard channels, choose the timer, test a card, "
                "view collections and rankings, or toggle automatic spawns.\n\n"
                f"**Spawn channel:** {format_channel_setting(cfg['spawn_channel_id'])}\n"
                f"**Leaderboard:** {format_channel_setting(cfg['leaderboard_channel_id'])}\n"
                f"**Timer:** {cfg['interval_seconds'] // 60} minutes\n"
                f"**Auto spawn:** {'ON' if cfg['enabled'] else 'OFF'}"
            ),
            color=PINK,
        )
        embed.set_footer(text="Anime cards • Cute animated art • Build your collection ♡")
        await interaction.response.send_message(embed=embed, view=AnimePanelView(interaction.guild_id), ephemeral=True)



async def setup(bot):
    await init_db()
    register_commands(bot)
    # Restore persistent collect buttons for cards still active after a restart.
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT guild_id,character_name,anime_title,message_id,expires_at FROM anime_active_spawn")
        active = await cur.fetchall()
    for guild_id, name, series, message_id, expires_at in active:
        if message_id and expires_at > time.time():
            bot.add_view(SpawnCardView(guild_id, name, series, message_id), message_id=message_id)
    if not spawn_scheduler.is_running():
        spawn_scheduler.start(bot)
