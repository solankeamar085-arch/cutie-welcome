import asyncio
import logging
import random
import sqlite3
import time
from pathlib import Path

import aiosqlite
import discord
from discord import app_commands

from config import DB_PATH
from success_messages import animate_interaction_success
from panel import send_success

log = logging.getLogger("cutie.leveling")
ACCENT = 0xECA9D2
DEFAULT_LEVEL_MESSAGE = "🎉 {user} reached **Level {level}**! Keep chatting and enjoy your time here 💗"
DEFAULT_RANK_TITLE = "{user} • Ranked Profile"
DEFAULT_RANK_MESSAGE = "Level **{level}**  •  Rank **{rank}**  •  XP **{xp}**"
DEFAULT_RANK_FOOTER = "CUTIE • Level & Ranked"

RANK_EMBLEMS = {
    "Unranked": "🌱", "Bronze": "🌼", "Silver": "🕊️",
    "Gold": "🦋", "Platinum": "🦚", "Diamond": "🦅",
    "Master": "🐺", "Grandmaster": "🦁",
}


def rank_emblem(rank: str) -> str:
    """Return the decorative nature emblem for a ranked tier."""
    return RANK_EMBLEMS.get(rank, "🌿")


def xp_needed(level: int) -> int:
    """XP needed to advance from this level to the next."""
    return max(100, int(100 * (level + 1) ** 1.35))


def level_from_xp(total_xp: int) -> tuple[int, int, int]:
    level, remaining = 0, max(0, int(total_xp))
    while remaining >= xp_needed(level):
        remaining -= xp_needed(level)
        level += 1
    return level, remaining, xp_needed(level)


def rank_for_level(level: int) -> str:
    ranks = [(1, "Bronze"), (5, "Silver"), (10, "Gold"), (20, "Platinum"),
             (30, "Diamond"), (40, "Master"), (50, "Grandmaster")]
    rank = "Unranked"
    for threshold, name in ranks:
        if level >= threshold:
            rank = name
    return rank


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS cutie_level_config(
            guild_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
            xp_min INTEGER NOT NULL DEFAULT 15, xp_max INTEGER NOT NULL DEFAULT 25,
            cooldown INTEGER NOT NULL DEFAULT 60, level_channel_id INTEGER,
            level_message TEXT NOT NULL DEFAULT '🎉 {user} reached **Level {level}**! Keep chatting and enjoy your time here 💗',
            announce_enabled INTEGER NOT NULL DEFAULT 1,
            rank_title TEXT NOT NULL DEFAULT '{user} • Ranked Profile',
            rank_message TEXT NOT NULL DEFAULT 'Level **{level}**  •  Rank **{rank}**  •  XP **{xp}**',
            rank_footer TEXT NOT NULL DEFAULT 'CUTIE • Level & Ranked',
            rank_banner_url TEXT,
            leaderboard_title TEXT NOT NULL DEFAULT '🏆 Level Leaderboard',
            leaderboard_description TEXT NOT NULL DEFAULT 'Top members by total XP',
            leaderboard_footer TEXT NOT NULL DEFAULT 'CUTIE • Level & Ranked',
            leaderboard_banner_url TEXT,
            weekly_leaderboard_channel_id INTEGER,
            weekly_leaderboard_enabled INTEGER NOT NULL DEFAULT 0,
            weekly_leaderboard_last_post TEXT
        )""")
        cur = await db.execute("PRAGMA table_info(cutie_level_config)")
        columns = {row[1] for row in await cur.fetchall()}
        migrations = {
            "leaderboard_title": "TEXT NOT NULL DEFAULT '🏆 Level Leaderboard'",
            "leaderboard_description": "TEXT NOT NULL DEFAULT 'Top members by total XP'",
            "leaderboard_footer": "TEXT NOT NULL DEFAULT 'CUTIE • Level & Ranked'",
            "leaderboard_banner_url": "TEXT",
            "weekly_leaderboard_channel_id": "INTEGER",
            "weekly_leaderboard_enabled": "INTEGER NOT NULL DEFAULT 0",
            "weekly_leaderboard_last_post": "TEXT",
        }
        for name, definition in migrations.items():
            if name not in columns:
                await db.execute(f"ALTER TABLE cutie_level_config ADD COLUMN {name} {definition}")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS cutie_levels(
            guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            xp INTEGER NOT NULL DEFAULT 0, last_message REAL NOT NULL DEFAULT 0,
            PRIMARY KEY(guild_id,user_id)
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS cutie_level_rewards(
            guild_id INTEGER NOT NULL, level INTEGER NOT NULL, role_id INTEGER NOT NULL,
            PRIMARY KEY(guild_id,level), UNIQUE(guild_id,role_id)
        )""")
        await db.commit()


async def get_config(guild_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        row = await (await db.execute("SELECT * FROM cutie_level_config WHERE guild_id=?", (guild_id,))).fetchone()
        if row:
            return dict(row)
        await db.execute("INSERT OR IGNORE INTO cutie_level_config(guild_id) VALUES(?)", (guild_id,))
        await db.commit()
        row = await (await db.execute("SELECT * FROM cutie_level_config WHERE guild_id=?", (guild_id,))).fetchone()
        return dict(row)


async def save_config(guild_id, **values):
    allowed = {"enabled", "xp_min", "xp_max", "cooldown", "level_channel_id", "level_message",
               "announce_enabled", "rank_title", "rank_message", "rank_footer", "rank_banner_url",
               "leaderboard_title", "leaderboard_description", "leaderboard_footer", "leaderboard_banner_url",
               "weekly_leaderboard_channel_id", "weekly_leaderboard_enabled", "weekly_leaderboard_last_post"}
    values = {k: v for k, v in values.items() if k in allowed}
    if not values:
        return
    await get_config(guild_id)
    query = ", ".join(f"{k}=?" for k in values)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"UPDATE cutie_level_config SET {query} WHERE guild_id=?",
                         (*values.values(), guild_id))
        await db.commit()


async def get_member_xp(guild_id, user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        row = await (await db.execute("SELECT xp FROM cutie_levels WHERE guild_id=? AND user_id=?",
                                      (guild_id, user_id))).fetchone()
    return int(row[0]) if row else 0


async def get_top(guild_id, limit=10):
    async with aiosqlite.connect(DB_PATH) as db:
        rows = await (await db.execute(
            "SELECT user_id,xp FROM cutie_levels WHERE guild_id=? ORDER BY xp DESC,user_id ASC LIMIT ?",
            (guild_id, limit))).fetchall()
    return rows


async def add_message_xp(guild_id, user_id, amount, cooldown):
    now = time.time()
    async with aiosqlite.connect(DB_PATH) as db:
        # Acquire SQLite write lock before reading cooldown/XP so concurrent messages
        # cannot both pass the cooldown and overwrite each other's XP update.
        await db.execute("BEGIN IMMEDIATE")
        await db.execute("INSERT OR IGNORE INTO cutie_levels(guild_id,user_id) VALUES(?,?)", (guild_id,user_id))
        row = await (await db.execute("SELECT xp,last_message FROM cutie_levels WHERE guild_id=? AND user_id=?",
                                      (guild_id,user_id))).fetchone()
        if now - float(row[1]) < cooldown:
            await db.commit()
            return None
        old_xp = int(row[0])
        old_level = level_from_xp(old_xp)[0]
        new_xp = old_xp + amount
        new_level = level_from_xp(new_xp)[0]
        await db.execute("UPDATE cutie_levels SET xp=?,last_message=? WHERE guild_id=? AND user_id=?",
                         (new_xp,now,guild_id,user_id))
        await db.commit()
    return old_level, new_level, new_xp


async def reward_roles(guild_id, level):
    async with aiosqlite.connect(DB_PATH) as db:
        rows = await (await db.execute(
            "SELECT role_id FROM cutie_level_rewards WHERE guild_id=? AND level<=? ORDER BY level",
            (guild_id,level))).fetchall()
    return [int(row[0]) for row in rows]


async def set_reward(guild_id, level, role_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO cutie_level_rewards(guild_id,level,role_id) VALUES(?,?,?) "
                         "ON CONFLICT(guild_id,level) DO UPDATE SET role_id=excluded.role_id",
                         (guild_id,level,role_id))
        await db.commit()


async def remove_reward(guild_id, level):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM cutie_level_rewards WHERE guild_id=? AND level=?", (guild_id,level))
        await db.commit()


async def handle_message(message):
    """Award XP and apply configured rewards only for eligible guild messages."""
    if message.guild is None or message.author.bot or not isinstance(message.author, discord.Member):
        return
    cfg = await get_config(message.guild.id)
    if not cfg["enabled"]:
        return
    amount = random.randint(int(cfg["xp_min"]), int(cfg["xp_max"]))
    result = await add_message_xp(message.guild.id, message.author.id, amount, int(cfg["cooldown"]))
    if result is None:
        return
    old_level, new_level, total_xp = result
    if new_level <= old_level:
        return
    # Grant all milestones crossed if one message advances multiple levels.
    for role_id in await reward_roles(message.guild.id, new_level):
        role = message.guild.get_role(role_id)
        if role is None or role.is_default() or role.managed:
            log.warning("Configured level reward role %s is missing/invalid in guild %s", role_id, message.guild.id)
            continue
        if role >= message.guild.me.top_role:
            log.warning("Cannot grant level reward %s: it is above/equal to CUTIE role in guild %s", role_id, message.guild.id)
            continue
        try:
            if role not in message.author.roles:
                await message.author.add_roles(role, reason=f"CUTIE level reward at level {new_level}")
        except discord.HTTPException:
            log.exception("Failed to grant level reward %s to member %s", role_id, message.author.id)
    if not cfg.get("announce_enabled", 1):
        return
    target = message.guild.get_channel(cfg.get("level_channel_id") or message.channel.id)
    if not isinstance(target, discord.TextChannel):
        target = message.channel
    template = cfg.get("level_message") or DEFAULT_LEVEL_MESSAGE
    rank = rank_for_level(new_level)
    text = format_card(template, message.author, new_level, rank, total_xp)
    announcement = level_up_announcement_embed(message.author, new_level, rank, total_xp, text, cfg)
    try:
        # One combined embed for level, XP growth and ranked tier; one actual ping in content.
        await target.send(content=message.author.mention, embed=announcement,
                          allowed_mentions=discord.AllowedMentions(users=[message.author], roles=False, everyone=False))
    except discord.HTTPException:
        log.exception("Failed to send level-up announcement in guild %s", message.guild.id)


def format_card(template, member, level, rank, xp):
    replacements = {"user": discord.utils.escape_markdown(member.display_name),
                    "mention": discord.utils.escape_markdown(member.display_name),
                    "member": discord.utils.escape_markdown(member.display_name),
                    "username": discord.utils.escape_markdown(member.name),
                    "display_name": discord.utils.escape_markdown(member.display_name),
                    "level": str(level), "rank": rank, "xp": str(xp),
                    "server": discord.utils.escape_markdown(member.guild.name)}
    for key, value in replacements.items():
        template = template.replace("{" + key + "}", value)
    return template


def level_up_announcement_embed(member, level, rank, total_xp, message_text, cfg):
    """Build one compact announcement containing level-up copy, XP progress and rank."""
    current_level, progress, needed = level_from_xp(total_xp)
    embed = discord.Embed(
        title=f"🎉 {discord.utils.escape_markdown(member.display_name)} reached Level {level}!",
        description=message_text,
        color=ACCENT,
    )
    embed.add_field(name="📊 Level Growth", value=f"**{progress:,} / {needed:,} XP**\n{current_level} → {current_level + 1}  •  Total XP: {total_xp:,}", inline=False)
    embed.add_field(name="🏆 Ranked Tier", value=f"**{rank_emblem(rank)} {rank}**", inline=False)
    embed.set_thumbnail(url=member.display_avatar.url)
    if cfg.get("rank_banner_url"):
        embed.set_image(url=cfg["rank_banner_url"])
    embed.set_footer(text=cfg.get("rank_footer") or DEFAULT_RANK_FOOTER)
    return embed


def level_embed(member, xp, cfg):
    level, progress, needed = level_from_xp(xp)
    rank = rank_for_level(level)
    embed = discord.Embed(title=format_card(cfg["rank_title"], member, level, rank, xp),
                          description=format_card(cfg["rank_message"], member, level, rank, xp),
                          color=ACCENT)
    embed.add_field(name="📊 Level Progress", value=f"**{progress:,} / {needed:,} XP**\n{level} → {level + 1}", inline=False)
    embed.add_field(name="🌸 Ranked Tier", value=f"**{rank_emblem(rank)} {rank}**", inline=True)
    embed.set_thumbnail(url=member.display_avatar.url)
    if cfg.get("rank_banner_url"):
        embed.set_image(url=cfg["rank_banner_url"])
    if cfg.get("rank_footer"):
        embed.set_footer(text=cfg["rank_footer"])
    return embed


def panel_embed(title, description):
    return discord.Embed(title=f"🎀 CUTIE • {title}", description=description, color=ACCENT)


class LevelMessageModal(discord.ui.Modal, title="💌 Edit Level-Up Message"):
    message = discord.ui.TextInput(label="Message • tags {user} {level} {rank}", style=discord.TextStyle.paragraph, max_length=900, default=DEFAULT_LEVEL_MESSAGE)
    def __init__(self, guild_id, current):
        super().__init__()
        self.guild_id = guild_id
        self.message.default = current.get("level_message") or DEFAULT_LEVEL_MESSAGE
    async def on_submit(self, interaction):
        await save_config(self.guild_id, level_message=self.message.value.strip())
        await animate_interaction_success(interaction, "Level-Up Message Saved!", "Your level-up message has been saved.", 0xBFE8D0, "🌸  ✧  ⭐  ✧  💗")


class RankedCardModal(discord.ui.Modal, title="🏆 Customize Ranked Card"):
    title_text = discord.ui.TextInput(label="Card title • tags {user} {level} {rank}", max_length=256)
    message = discord.ui.TextInput(label="Card description • tags {level} {rank} {xp}", style=discord.TextStyle.paragraph, max_length=900)
    footer = discord.ui.TextInput(label="Card footer", max_length=200, required=False)
    def __init__(self, guild_id, cfg):
        super().__init__()
        self.guild_id = guild_id
        self.title_text.default = cfg.get("rank_title") or DEFAULT_RANK_TITLE
        self.message.default = cfg.get("rank_message") or DEFAULT_RANK_MESSAGE
        self.footer.default = cfg.get("rank_footer") or DEFAULT_RANK_FOOTER
    async def on_submit(self, interaction):
        await save_config(self.guild_id, rank_title=self.title_text.value.strip(),
                          rank_message=self.message.value.strip(), rank_footer=self.footer.value.strip())
        await animate_interaction_success(interaction, "Ranked Card Text Saved!", "Your ranked card text customization is saved. Use Upload Banner to add an image, then Preview My Card.", 0xBFE8D0, "🎨  ✧  🏆  ✧  💗")


class XPSettingsModal(discord.ui.Modal, title="⚙️ Level XP Settings"):
    xp_min = discord.ui.TextInput(label="Minimum XP per message (1–100)", max_length=3)
    xp_max = discord.ui.TextInput(label="Maximum XP per message (1–150)", max_length=3)
    cooldown = discord.ui.TextInput(label="Message XP cooldown in seconds (10–600)", max_length=3)
    def __init__(self, guild_id, cfg):
        super().__init__()
        self.guild_id = guild_id
        self.xp_min.default = str(cfg["xp_min"])
        self.xp_max.default = str(cfg["xp_max"])
        self.cooldown.default = str(cfg["cooldown"])
    async def on_submit(self, interaction):
        try:
            low, high, cooldown = int(self.xp_min.value), int(self.xp_max.value), int(self.cooldown.value)
            if not (1 <= low <= 100 and low <= high <= 150 and 10 <= cooldown <= 600):
                raise ValueError
        except ValueError:
            return await interaction.response.send_message("Valid settings: XP min 1–100, max min–150, cooldown 10–600 seconds 💗", ephemeral=True)
        await save_config(self.guild_id, xp_min=low, xp_max=high, cooldown=cooldown)
        await animate_interaction_success(interaction, "XP Settings Saved!", f"**{low}–{high} XP**, **{cooldown}s cooldown** ⚙️", 0xBFE8D0, "⚙️  ✧  ⭐  ✧  💗")


class LevelStudio(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=600)
        self.guild_id = guild_id
    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is needed for Level Studio 💗", ephemeral=True)
            return False
        return True
    @discord.ui.button(label="Enable / Disable", emoji="⚙️", style=discord.ButtonStyle.primary, row=0)
    async def toggle(self, i, b):
        cfg = await get_config(self.guild_id)
        new_state = 0 if cfg["enabled"] else 1
        await save_config(self.guild_id, enabled=new_state)
        cfg = await get_config(self.guild_id)
        await i.response.defer()
        await i.edit_original_response(embed=panel_embed("Level Studio", f"Level system: **{'ON' if cfg['enabled'] else 'OFF'}**\nXP range: {cfg['xp_min']}–{cfg['xp_max']}\nCooldown: {cfg['cooldown']} sec\nLevel-up channel: {i.guild.get_channel(cfg['level_channel_id']).mention if cfg['level_channel_id'] and i.guild.get_channel(cfg['level_channel_id']) else 'Same channel as member'}"), view=self)
        await animate_interaction_success(i, "Level System Updated!", f"Leveling is now **{'ON' if cfg['enabled'] else 'OFF'}**. This setting is saved for your server 🌸", 0xBFE8D0, "🌸  ✧  ⭐  ✧  💗")
    @discord.ui.button(label="Edit Level Message", emoji="💌", style=discord.ButtonStyle.secondary, row=0)
    async def edit_message(self, i, b):
        await i.response.send_modal(LevelMessageModal(self.guild_id, await get_config(self.guild_id)))
    @discord.ui.button(label="Set Level Channel", emoji="📍", style=discord.ButtonStyle.secondary, row=1)
    async def channel(self, i, b):
        await i.response.send_message("Select the announcement channel:", view=LevelChannelPicker(self.guild_id), ephemeral=True)
    @discord.ui.button(label="Level Role Rewards", emoji="🎁", style=discord.ButtonStyle.success, row=1)
    async def rewards(self, i, b):
        await i.response.send_message(embed=panel_embed("Level Role Rewards", "Choose a reward level and a role. CUTIE will award that role when a member reaches the level. Use the Role Reward button below."), view=RewardStudio(self.guild_id), ephemeral=True)
    @discord.ui.button(label="XP Settings", emoji="⚙️", style=discord.ButtonStyle.secondary, row=2)
    async def xp_settings(self, i, b):
        await i.response.send_modal(XPSettingsModal(self.guild_id, await get_config(self.guild_id)))
    @discord.ui.button(label="Test Level-Up", emoji="🧪", style=discord.ButtonStyle.primary, row=3)
    async def test_level_up(self, i, b):
        cfg = await get_config(self.guild_id)
        channel = i.guild.get_channel(cfg.get("level_channel_id") or i.channel_id)
        if not isinstance(channel, discord.TextChannel):
            return await i.response.send_message("Set a level-up text channel first 📍", ephemeral=True)
        sample_level, sample_rank, sample_xp = 1, "Bronze", 100
        template = cfg.get("level_message") or DEFAULT_LEVEL_MESSAGE
        message_text = format_card(template, i.user, sample_level, sample_rank, sample_xp)
        announcement = level_up_announcement_embed(i.user, sample_level, sample_rank, sample_xp, message_text, cfg)
        try:
            await channel.send(
                content=i.user.mention,
                embed=announcement,
                allowed_mentions=discord.AllowedMentions(users=[i.user], roles=False, everyone=False),
            )
        except discord.HTTPException:
            log.exception("Failed to send level-up test in guild %s", i.guild_id)
            return await i.response.send_message("Could not send the test. Check CUTIE channel permissions and host logs 💗", ephemeral=True)
        await animate_interaction_success(i, "Level-Up Test Sent!", "The test announcement was posted in " + channel.mention + ". You should receive a real mention notification 🧪", 0xBFE8D0, "🌸  ✧  ⭐  ✧  💗")
    @discord.ui.button(label="Level Announcements", emoji="📣", style=discord.ButtonStyle.secondary, row=3)
    async def announcements(self, i, b):
        cfg = await get_config(self.guild_id)
        state = 0 if cfg["announce_enabled"] else 1
        await save_config(self.guild_id, announce_enabled=state)
        cfg = await get_config(self.guild_id)
        if cfg["announce_enabled"] != state:
            return await i.response.send_message("Announcement setting save couldn't be verified. Please retry 💗", ephemeral=True)
        await animate_interaction_success(i, "Level-Up Announcements Updated!", f"Level-up announcements are now **{'ON' if state else 'OFF'}** 📣", 0xBFE8D0, "📣  ✧  ⭐  ✧  💗")
    @discord.ui.button(label="Ranked Studio", emoji="🏆", style=discord.ButtonStyle.primary, row=2)
    async def ranked(self, i, b):
        cfg = await get_config(self.guild_id)
        await i.response.send_message(embed=panel_embed("Ranked Studio", "Ranks are calculated from level automatically:\n🌼 Bronze 1 • 🕊️ Silver 5 • 🦋 Gold 10 • 🦚 Platinum 20 • 🦅 Diamond 30 • 🐺 Master 40 • 🦁 Grandmaster 50\nNature-themed emblems upgrade with your rank. Customize the card banner, title, description and footer below."), view=RankedStudio(self.guild_id), ephemeral=True)
    @discord.ui.button(label="Home", emoji="🏠", style=discord.ButtonStyle.secondary, row=4)
    async def home(self, i, b):
        await i.response.edit_message(embed=level_home_embed(await get_config(self.guild_id)), view=LevelHome(self.guild_id))


class LevelChannelPicker(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=180); self.guild_id = guild_id
        self.add_item(LevelChannelSelect())
    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission required 💗", ephemeral=True)
            return False
        return True


class LevelChannelSelect(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(channel_types=[discord.ChannelType.text], placeholder="🔎 Search level-up channel", min_values=1, max_values=1)
    async def callback(self, i):
        channel = i.guild.get_channel(self.values[0].id)
        if not isinstance(channel, discord.TextChannel):
            return await i.response.send_message("Please select a valid text channel 💗", ephemeral=True)
        await save_config(self.view.guild_id, level_channel_id=channel.id)
        await animate_interaction_success(i, "Level Channel Saved!", f"Level announcements will go to {channel.mention} from now on 📍", 0xBFE8D0, "📍  ✧  🌸  ✧  💗")

class RewardStudio(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=300); self.guild_id = guild_id
    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission required 💗", ephemeral=True); return False
        return True
    @discord.ui.button(label="Set Level Role Reward", emoji="🎁", style=discord.ButtonStyle.success, row=0)
    async def set_role(self, i, b):
        await i.response.send_modal(RewardLevelModal(self.guild_id))
    @discord.ui.button(label="Add Another Role", emoji="➕", style=discord.ButtonStyle.success, row=0)
    async def add_another(self, i, b):
        await i.response.send_modal(RewardLevelModal(self.guild_id))
    @discord.ui.button(label="Remove Reward", emoji="🧹", style=discord.ButtonStyle.secondary, row=0)
    async def remove(self, i, b):
        await i.response.send_modal(RemoveRewardModal(self.guild_id))


class RewardLevelModal(discord.ui.Modal, title="🎁 Add Level Role"):
    level = discord.ui.TextInput(label="Required level (1–500)", placeholder="Example: 5", max_length=3)
    def __init__(self, guild_id):
        super().__init__(); self.guild_id = guild_id
    async def on_submit(self, i):
        try:
            level = int(self.level.value)
            if not 1 <= level <= 500:
                raise ValueError
        except ValueError:
            return await i.response.send_message("Enter a level from 1–500 💗", ephemeral=True)
        await i.response.send_message(
            f"Choose the reward role for **Level {level}** from the menu below:",
            view=RewardRolePicker(self.guild_id, level), ephemeral=True
        )


class RewardRolePicker(discord.ui.View):
    def __init__(self, guild_id, level):
        super().__init__(timeout=180)
        self.guild_id, self.level = guild_id, level
        self.add_item(RewardRoleSelect())

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission required 💗", ephemeral=True)
            return False
        return True


class RewardRoleSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(placeholder="🔎 Search and choose a server role", min_values=1, max_values=1)

    async def callback(self, i):
        role = self.values[0]
        me = i.guild.me
        if role.is_default() or role.managed:
            return await i.response.send_message("Please select a normal, assignable server role 💗", ephemeral=True)
        if me is None or not me.guild_permissions.manage_roles or role >= me.top_role:
            return await i.response.send_message(
                "CUTIE needs Manage Roles permission and its bot role must be above the selected reward role 💗",
                ephemeral=True
            )
        try:
            await set_reward(self.view.guild_id, self.view.level, role.id)
        except sqlite3.IntegrityError:
            return await i.response.send_message(
                f"{role.mention} is already assigned to another level. Remove/change that reward first 💗",
                ephemeral=True
            )
        async with aiosqlite.connect(DB_PATH) as db:
            saved = await (await db.execute("SELECT role_id FROM cutie_level_rewards WHERE guild_id=? AND level=?", (self.view.guild_id, self.view.level))).fetchone()
        if not saved or int(saved[0]) != role.id:
            return await i.response.send_message("Level reward save couldn't be verified. Please retry and check CUTIE's database/logs 💗", ephemeral=True)
        await animate_interaction_success(i, "Level Role Reward Saved!", f"{role.mention} is now the reward at **Level {self.view.level}** 🎁", 0xBFE8D0, "🎁  ✧  ⭐  ✧  💗")
        await i.followup.send("Use **Add Another Role** below to configure the next level.", view=RewardStudio(self.view.guild_id), ephemeral=True)


class RemoveRewardModal(discord.ui.Modal, title="🧹 Remove Level Reward"):
    level = discord.ui.TextInput(label="Level whose reward should be removed (1–500)", max_length=3)
    def __init__(self, guild_id): super().__init__(); self.guild_id = guild_id
    async def on_submit(self, i):
        try: level = int(self.level.value)
        except ValueError: return await i.response.send_message("Enter a valid level number 💗", ephemeral=True)
        await remove_reward(self.guild_id, level)
        async with aiosqlite.connect(DB_PATH) as db:
            saved = await (await db.execute("SELECT role_id FROM cutie_level_rewards WHERE guild_id=? AND level=?", (self.guild_id, level))).fetchone()
        if saved:
            return await i.response.send_message("Reward removal couldn't be verified. Please retry and check CUTIE's database/logs 💗", ephemeral=True)
        await animate_interaction_success(i, "Level Reward Removed!", f"No reward role is configured at Level {level} now 🧹", 0xBFE8D0, "🧹  ✧  ⭐  ✧  💗")


class LeaderboardModal(discord.ui.Modal, title="🏆 Customize Leaderboard"):
    title_text = discord.ui.TextInput(label="Leaderboard title", max_length=256)
    description = discord.ui.TextInput(label="Description / subtitle", max_length=900, required=False)
    footer = discord.ui.TextInput(label="Footer", max_length=200, required=False)
    banner = discord.ui.TextInput(label="Banner image URL (https://) • blank removes", max_length=500, required=False)

    def __init__(self, guild_id, cfg):
        super().__init__()
        self.guild_id = guild_id
        self.title_text.default = cfg.get("leaderboard_title") or "🏆 Level Leaderboard"
        self.description.default = cfg.get("leaderboard_description") or "Top members by total XP"
        self.footer.default = cfg.get("leaderboard_footer") or "CUTIE • Level & Ranked"
        self.banner.default = cfg.get("leaderboard_banner_url") or ""

    async def on_submit(self, i):
        url = self.banner.value.strip()
        if url and not url.startswith(("https://", "http://")):
            return await i.response.send_message("Banner URL must begin with https:// or http:// 💗", ephemeral=True)
        await save_config(self.guild_id, leaderboard_title=self.title_text.value.strip(),
                          leaderboard_description=self.description.value.strip(),
                          leaderboard_footer=self.footer.value.strip(),
                          leaderboard_banner_url=url or None)
        cfg = await get_config(self.guild_id)
        if (cfg.get("leaderboard_title") != self.title_text.value.strip()
                or cfg.get("leaderboard_description") != self.description.value.strip()
                or cfg.get("leaderboard_footer") != self.footer.value.strip()
                or cfg.get("leaderboard_banner_url") != (url or None)):
            return await i.response.send_message("Leaderboard design save couldn't be verified. Please retry 💗", ephemeral=True)
        await animate_interaction_success(i, "Leaderboard Design Saved!", "Your title, description, footer and banner setting are saved 🎨", 0xBFE8D0, "🎨  ✧  🏆  ✧  💗")


class LeaderboardBannerUploadModal(discord.ui.Modal, title='🖼️ Upload Leaderboard Banner'):
    upload = discord.ui.Label(text='Choose leaderboard banner', description='PNG, JPG, GIF or WEBP • max 8 MB', component=discord.ui.FileUpload(required=True, min_values=1, max_values=1))
    def __init__(self, guild_id):
        super().__init__(); self.guild_id = guild_id
    async def on_submit(self, i):
        if not self.upload.component.values:
            return await i.response.send_message('Please attach a banner image first 💗', ephemeral=True)
        attachment = self.upload.component.values[0]
        if attachment.content_type not in {'image/png', 'image/jpeg', 'image/gif', 'image/webp'} or attachment.size > 8 * 1024 * 1024:
            return await i.response.send_message('Upload PNG/JPG/GIF/WEBP under 8 MB 💗', ephemeral=True)
        try:
            posted = await i.channel.send(content='🖼️ **CUTIE Leaderboard Banner** — uploaded by a server manager.', file=await attachment.to_file())
            await save_config(self.guild_id, leaderboard_banner_url=posted.attachments[0].url)
        except (discord.HTTPException, IndexError):
            log.exception('Leaderboard banner upload failed in guild %s', self.guild_id)
            return await i.response.send_message('Banner upload failed. Check bot permissions and try again 💗', ephemeral=True)
        cfg = await get_config(self.guild_id)
        if not cfg.get("leaderboard_banner_url") or cfg.get("leaderboard_banner_url") != posted.attachments[0].url:
            return await i.response.send_message('Banner upload could not be verified in saved settings. Please retry 💗', ephemeral=True)
        await animate_interaction_success(i, "Leaderboard Banner Saved!", "Your uploaded banner is stored and ready for the weekly leaderboard 🎀", 0xBFE8D0, "🖼️  ✧  🏆  ✧  💗")


class LeaderboardChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, guild_id):
        super().__init__(placeholder='🔎 Search weekly leaderboard channel…', channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=1)
        self.guild_id = guild_id
    async def callback(self, i):
        channel = self.values[0]
        await save_config(self.guild_id, weekly_leaderboard_channel_id=channel.id, weekly_leaderboard_enabled=1)
        await send_success(i, "Leaderboard Channel Saved", f"Weekly leaderboard channel: {channel.mention}\nSunday auto-post is ON 🗓️")


class LeaderboardStudio(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=300); self.guild_id = guild_id
        # The channel picker must be mounted in the Studio view, not merely defined.
        self.add_item(LeaderboardChannelSelect(guild_id))

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission required 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Customize Leaderboard", emoji="🎨", style=discord.ButtonStyle.primary, row=0)
    async def customize(self, i, b):
        await i.response.send_modal(LeaderboardModal(self.guild_id, await get_config(self.guild_id)))

    @discord.ui.button(label="Upload Banner", emoji="🖼️", style=discord.ButtonStyle.success, row=0)
    async def upload_banner(self, i, b):
        await i.response.send_modal(LeaderboardBannerUploadModal(self.guild_id))

    @discord.ui.button(label="Preview Leaderboard", emoji="👀", style=discord.ButtonStyle.secondary, row=0)
    async def preview(self, i, b):
        await i.response.send_message(embed=await leaderboard_embed(i.guild, await get_config(self.guild_id)), ephemeral=True)

    @discord.ui.button(label="Post Test", emoji="🧪", style=discord.ButtonStyle.success, row=3)
    async def post_test(self, i, b):
        cfg = await get_config(self.guild_id)
        channel_id = cfg.get("weekly_leaderboard_channel_id")
        channel = i.guild.get_channel(int(channel_id)) if channel_id else None
        if not isinstance(channel, discord.TextChannel):
            return await i.response.send_message("Choose a leaderboard channel from the dropdown first 💗", ephemeral=True)
        try:
            await channel.send(embed=await leaderboard_embed(i.guild, cfg), allowed_mentions=discord.AllowedMentions.none())
        except discord.Forbidden:
            return await i.response.send_message("I need View Channel, Send Messages and Embed Links permissions there 💗", ephemeral=True)
        await send_success(i, "Leaderboard Test Posted", f"Test leaderboard successfully posted in {channel.mention} 🎀")

    @discord.ui.button(label="Weekly Auto-Post", emoji="🗓️", style=discord.ButtonStyle.primary, row=2)
    async def weekly_toggle(self, i, b):
        cfg = await get_config(self.guild_id)
        if not cfg.get("weekly_leaderboard_channel_id"):
            return await i.response.send_message("Choose a leaderboard channel first using the channel selector 💗", ephemeral=True)
        enabled = 0 if cfg.get("weekly_leaderboard_enabled") else 1
        await save_config(self.guild_id, weekly_leaderboard_enabled=enabled)
        await send_success(i, "Weekly Leaderboard Updated", f"Sunday leaderboard auto-post: **{'ON' if enabled else 'OFF'}** • Every Sunday at 9:00 AM India time 🇮🇳")

    @discord.ui.button(label="Home", emoji="🏠", style=discord.ButtonStyle.secondary, row=4)
    async def home(self, i, b):
        await i.response.edit_message(embed=level_home_embed(await get_config(self.guild_id)), view=LevelHome(self.guild_id))


async def leaderboard_embed(guild, cfg):
    rows = await get_top(guild.id, 10)
    lines = []
    for n, row in enumerate(rows, 1):
        member = guild.get_member(int(row[0]))
        name = member.display_name if member else f"Member {row[0]}"
        lvl = level_from_xp(int(row[1]))[0]
        lines.append(f"**{n}.** {name} — {rank_emblem(rank_for_level(lvl))} **{rank_for_level(lvl)}** · Level **{lvl}** · {int(row[1]):,} XP")
    embed = discord.Embed(title=cfg.get("leaderboard_title") or "🏆 Level Leaderboard",
                          description=(cfg.get("leaderboard_description") or "Top members by total XP") +
                          ("\n\n" + "\n".join(lines) if lines else "\n\nNo level data yet."),
                          color=ACCENT)
    if cfg.get("leaderboard_banner_url"):
        embed.set_image(url=cfg["leaderboard_banner_url"])
    if cfg.get("leaderboard_footer"):
        embed.set_footer(text=cfg["leaderboard_footer"])
    return embed


class RankedBannerUploadModal(discord.ui.Modal, title="🖼️ Upload Ranked Card Banner"):
    upload = discord.ui.Label(
        text="Choose banner image",
        description="PNG, JPG, GIF or WEBP • max 8 MB",
        component=discord.ui.FileUpload(required=True, min_values=1, max_values=1),
    )
    def __init__(self, guild_id):
        super().__init__(); self.guild_id = guild_id
    async def on_submit(self, i):
        if not self.upload.component.values:
            return await i.response.send_message("Please attach an image first 💗", ephemeral=True)
        attachment = self.upload.component.values[0]
        if attachment.content_type not in {"image/png", "image/jpeg", "image/gif", "image/webp"} or attachment.size > 8 * 1024 * 1024:
            return await i.response.send_message("Please upload PNG/JPG/GIF/WEBP under 8 MB 💗", ephemeral=True)
        if i.channel is None:
            return await i.response.send_message("Try banner upload from a server text channel 💗", ephemeral=True)
        try:
            uploaded = await i.channel.send(
                content="🖼️ **CUTIE Ranked Card Banner** — uploaded by a server manager.",
                file=await attachment.to_file()
            )
            await save_config(self.guild_id, rank_banner_url=uploaded.attachments[0].url)
        except (discord.HTTPException, IndexError):
            log.exception("Failed to upload/save ranked card banner for guild %s", self.guild_id)
            return await i.response.send_message("Banner upload failed. Check bot permissions and try again 💗", ephemeral=True)
        await i.response.send_message("Ranked Card banner uploaded and saved! 🎨 Image is posted in this channel for persistent storage. Use Preview My Card to check it.", ephemeral=True)


class RankedStudio(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=300); self.guild_id = guild_id
    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission required 💗", ephemeral=True); return False
        return True
    @discord.ui.button(label="Customize Card", emoji="🎨", style=discord.ButtonStyle.primary, row=0)
    async def customize(self, i, b):
        await i.response.send_modal(RankedCardModal(self.guild_id, await get_config(self.guild_id)))
    @discord.ui.button(label="Upload Banner", emoji="🖼️", style=discord.ButtonStyle.success, row=0)
    async def upload_banner(self, i, b):
        await i.response.send_modal(RankedBannerUploadModal(self.guild_id))
    @discord.ui.button(label="Preview My Card", emoji="👀", style=discord.ButtonStyle.secondary, row=0)
    async def preview(self, i, b):
        cfg = await get_config(self.guild_id); xp = await get_member_xp(self.guild_id, i.user.id)
        await i.response.send_message(embed=level_embed(i.user, xp, cfg), ephemeral=True)
    @discord.ui.button(label="Test Card Here", emoji="🧪", style=discord.ButtonStyle.secondary, row=1)
    async def test_card(self, i, b):
        cfg = await get_config(self.guild_id)
        xp = await get_member_xp(self.guild_id, i.user.id)
        embed = level_embed(i.user, xp, cfg)
        await i.response.send_message(content="🧪 **CUTIE Ranked Card Test** — preview using your current level and XP.", embed=embed)
    @discord.ui.button(label="Home", emoji="🏠", style=discord.ButtonStyle.secondary, row=4)
    async def home(self, i, b):
        await i.response.edit_message(embed=level_home_embed(await get_config(self.guild_id)), view=LevelHome(self.guild_id))


def level_home_embed(cfg):
    return panel_embed("Level & Ranked Control Panel",
        f"System: **{'ON' if cfg['enabled'] else 'OFF'}**\nXP per eligible message: **{cfg['xp_min']}–{cfg['xp_max']}**\nCooldown: **{cfg['cooldown']} sec**\nLevel-up announcement: **{'ON' if cfg['announce_enabled'] else 'OFF'}**\n\nChoose Level Studio, Ranked Studio or Leaderboard Studio below. Customize XP, level-up messages, reward roles, ranked cards and leaderboard design. Settings are saved separately for each server.")


class LevelHome(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=600); self.guild_id = guild_id
    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is needed for Level Setup 💗", ephemeral=True); return False
        return True
    @discord.ui.button(label="Level Studio", emoji="📈", style=discord.ButtonStyle.primary, row=0)
    async def level(self, i, b):
        cfg = await get_config(self.guild_id)
        await i.response.edit_message(embed=panel_embed("Level Studio", f"System: **{'ON' if cfg['enabled'] else 'OFF'}**\nXP: {cfg['xp_min']}–{cfg['xp_max']} per message\nCooldown: {cfg['cooldown']} sec\nManage announcements, level reward roles and Ranked Studio."), view=LevelStudio(self.guild_id))
    @discord.ui.button(label="Ranked Studio", emoji="🏆", style=discord.ButtonStyle.success, row=0)
    async def ranked(self, i, b):
        await i.response.edit_message(embed=panel_embed("Ranked Studio", "Customize ranked card banner, title, description and footer; preview your profile card."), view=RankedStudio(self.guild_id))
    @discord.ui.button(label="Leaderboard Studio", emoji="📊", style=discord.ButtonStyle.secondary, row=1)
    async def leaderboard(self, i, b):
        await i.response.edit_message(embed=panel_embed("Leaderboard Studio", "Customize title, description, footer and banner. Preview the leaderboard from this panel."), view=LeaderboardStudio(self.guild_id))
    @discord.ui.button(label="Refresh", emoji="🔄", style=discord.ButtonStyle.secondary, row=4)
    async def refresh(self, i, b):
        await i.response.edit_message(embed=level_home_embed(await get_config(self.guild_id)), view=self)


level_group = app_commands.Group(name="levelranked", description="CUTIE Level, Ranked & Leaderboard Control Center")


@level_group.command(name="setup", description="Open the all-in-one Level, Ranked & Leaderboard Control Center")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def level_setup(interaction: discord.Interaction):
    cfg = await get_config(interaction.guild_id)
    home = level_home_embed(cfg)
    home.add_field(name="Ranked Card Banner", value="Configured" if cfg.get("rank_banner_url") else "Not set", inline=True)
    home.add_field(name="Banner Customization", value="Use Ranked Studio → Upload Banner to add or replace the card image.", inline=False)
    await interaction.response.send_message(embed=home, view=LevelHome(interaction.guild_id), ephemeral=True)


@level_group.command(name="rank", description="Show your or another member's CUTIE rank card")
@app_commands.guild_only()
async def rank(interaction: discord.Interaction, member: discord.Member = None):
    member = member or interaction.user
    cfg = await get_config(interaction.guild_id)
    xp = await get_member_xp(interaction.guild_id, member.id)
    await interaction.response.send_message(embed=level_embed(member, xp, cfg))


@level_group.command(name="leaderboard", description="Show the top 10 CUTIE level members")
@app_commands.guild_only()
async def leaderboard(interaction: discord.Interaction):
    await interaction.response.send_message(
        embed=await leaderboard_embed(interaction.guild, await get_config(interaction.guild_id))
    )


def weekly_leaderboard_due(now, last_post):
    """Return true for Sunday 09:00+ IST if this guild has not posted today.

    The >= 9 hour window lets a host restart or brief outage recover later
    that Sunday, while the per-guild date marker still prevents duplicates.
    """
    return now.weekday() == 6 and now.hour >= 9 and now.date().isoformat() != last_post


async def weekly_leaderboard_scheduler(bot):
    """Post the configured leaderboard once each Sunday from 09:00 IST onward."""
    tz = ZoneInfo("Asia/Kolkata")
    await bot.wait_until_ready()
    while not bot.is_closed():
        now = datetime.now(tz)
        if now.weekday() == 6 and now.hour >= 9:
            for guild in bot.guilds:
                try:
                    cfg = await get_config(guild.id)
                    channel_id = cfg.get("weekly_leaderboard_channel_id")
                    if not cfg.get("weekly_leaderboard_enabled") or not channel_id or not weekly_leaderboard_due(now, cfg.get("weekly_leaderboard_last_post")):
                        continue
                    channel = guild.get_channel(int(channel_id))
                    if not isinstance(channel, discord.TextChannel):
                        log.warning("Weekly leaderboard channel missing for guild %s", guild.id)
                        continue
                    await channel.send(embed=await leaderboard_embed(guild, cfg), allowed_mentions=discord.AllowedMentions.none())
                    await save_config(guild.id, weekly_leaderboard_last_post=now.date().isoformat())
                except Exception:
                    log.exception("Weekly leaderboard auto-post failed for guild %s", guild.id)
        await asyncio.sleep(60)


async def setup(bot):
    await init_db()
    bot.tree.add_command(level_group)
