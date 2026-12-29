import asyncio
import logging
import re

import aiosqlite
import discord
from discord import app_commands

from config import DB_PATH
from success_messages import animate_interaction_success

log = logging.getLogger("cutie.channelguard")
ACCENT = 0xECA9D2
INVITE_PATTERN = re.compile(
    r"(?:https?://)?(?:discord\.gg/[A-Za-z0-9-]+|discord(?:app)?\.com/invite/[A-Za-z0-9-]+)",
    re.IGNORECASE,
)
CONFIG_FIELDS = {
    "link_channel_id", "media_channel_id", "count_channel_id",
    "link_enabled", "media_enabled", "count_enabled",
}


def valid_invite_message(content: str) -> bool:
    text = (content or "").strip()
    return bool(INVITE_PATTERN.findall(text)) and INVITE_PATTERN.sub("", text).strip() == ""


def valid_media_message(content: str, attachments) -> bool:
    return (
        not (content or "").strip()
        and bool(attachments)
        and all(
            (attachment.content_type or "").lower().startswith(("image/", "video/"))
            for attachment in attachments
        )
    )


def moderator_bypass_allowed(mode: str, has_manage_messages: bool, has_manage_guild: bool) -> bool:
    """Keep moderator bypass for purpose-only channels, but always validate counting."""
    return mode != "count" and (has_manage_messages or has_manage_guild)


def valid_count_message(content: str, attachment_count: int, expected: int, last_user, author_id: int) -> bool:
    text = (content or "").strip()
    return (
        re.fullmatch(r"[0-9]+", text) is not None
        and int(text) == expected
        and author_id != last_user
        and attachment_count == 0
    )


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cutie_channelguard (
                guild_id INTEGER PRIMARY KEY,
                link_channel_id INTEGER,
                media_channel_id INTEGER,
                count_channel_id INTEGER,
                link_enabled INTEGER NOT NULL DEFAULT 0,
                media_enabled INTEGER NOT NULL DEFAULT 0,
                count_enabled INTEGER NOT NULL DEFAULT 0,
                count_next INTEGER NOT NULL DEFAULT 1,
                count_last_user INTEGER
            )
        """)
        await db.commit()


async def get_config(guild_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM cutie_channelguard WHERE guild_id = ?", (guild_id,)
        )
        row = await cur.fetchone()
    if row:
        return dict(row)
    defaults = {
        "guild_id": guild_id, "link_channel_id": None, "media_channel_id": None,
        "count_channel_id": None, "link_enabled": 0, "media_enabled": 0,
        "count_enabled": 0, "count_next": 1, "count_last_user": None,
    }
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO cutie_channelguard (guild_id) VALUES (?)",
            (guild_id,),
        )
        await db.commit()
    return defaults


async def update_config(guild_id: int, **changes):
    if not changes or any(key not in CONFIG_FIELDS for key in changes):
        raise ValueError("Unsupported ChannelGuard setting")
    current = await get_config(guild_id)
    current.update(changes)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO cutie_channelguard (
                guild_id, link_channel_id, media_channel_id, count_channel_id,
                link_enabled, media_enabled, count_enabled, count_next, count_last_user
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                link_channel_id=excluded.link_channel_id,
                media_channel_id=excluded.media_channel_id,
                count_channel_id=excluded.count_channel_id,
                link_enabled=excluded.link_enabled,
                media_enabled=excluded.media_enabled,
                count_enabled=excluded.count_enabled
        """, (
            guild_id, current["link_channel_id"], current["media_channel_id"],
            current["count_channel_id"], current["link_enabled"],
            current["media_enabled"], current["count_enabled"],
            current["count_next"], current["count_last_user"],
        ))
        await db.commit()


async def save_count_state(guild_id: int, next_count: int, last_user: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO cutie_channelguard (guild_id) VALUES (?)",
            (guild_id,),
        )
        await db.execute(
            "UPDATE cutie_channelguard SET count_next = ?, count_last_user = ? WHERE guild_id = ?",
            (next_count, last_user, guild_id),
        )
        await db.commit()


def panel_embed(cfg: dict) -> discord.Embed:
    def channel_line(channel_id, enabled):
        channel = f"<#{channel_id}>" if channel_id else "Not selected"
        state = "🟢 ON" if enabled else "⚪ OFF"
        return f"{state} • {channel}"

    embed = discord.Embed(
        title="୨୧ CUTIE • ChannelGuard",
        description=(
            "Set up three purpose-only channels. CUTIE automatically removes messages "
            "that don't match the selected channel's rules. Choose a channel below, "
            "then use the ON/OFF buttons. 💗"
        ),
        color=ACCENT,
    )
    embed.add_field(name="🔗 Discord Invite Link Only", value=channel_line(cfg["link_channel_id"], cfg["link_enabled"]), inline=False)
    embed.add_field(name="🖼️ Image / Video Only", value=channel_line(cfg["media_channel_id"], cfg["media_enabled"]), inline=False)
    embed.add_field(name="🔢 Counting", value=channel_line(cfg["count_channel_id"], cfg["count_enabled"]), inline=False)
    embed.add_field(name="Next count", value=str(cfg["count_next"]), inline=True)
    embed.add_field(name="Last counter", value=f"<@{cfg['count_last_user']}>" if cfg["count_last_user"] else "None yet", inline=True)
    embed.set_footer(text="CUTIE • ChannelGuard settings are saved per server")
    return embed


class ChannelGuardPanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=600)
        self.guild_id = guild_id
        self.link_select = discord.ui.ChannelSelect(
            placeholder="🔎 Search invite-link channel",
            channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=0,
        )
        self.media_select = discord.ui.ChannelSelect(
            placeholder="🔎 Search image/video channel",
            channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=1,
        )
        self.count_select = discord.ui.ChannelSelect(
            placeholder="🔎 Search counting channel",
            channel_types=[discord.ChannelType.text], min_values=1, max_values=1, row=2,
        )
        self.link_select.callback = self.link_channel
        self.media_select.callback = self.media_channel
        self.count_select.callback = self.count_channel
        self.add_item(self.link_select)
        self.add_item(self.media_select)
        self.add_item(self.count_select)

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "Manage Server permission is required to configure ChannelGuard 💗",
                ephemeral=True,
            )
            return False
        return True

    async def refresh(self, interaction: discord.Interaction):
        await interaction.response.edit_message(embed=panel_embed(await get_config(self.guild_id)), view=self)

    async def refresh_after_save(self, interaction: discord.Interaction):
        await interaction.edit_original_response(embed=panel_embed(await get_config(self.guild_id)), view=self)

    async def link_channel(self, interaction: discord.Interaction):
        channel = self.link_select.values[0]
        await update_config(self.guild_id, link_channel_id=channel.id)
        await interaction.response.defer()
        await self.refresh_after_save(interaction)
        await animate_interaction_success(interaction, "Invite Channel Saved!", f"Discord invite links are now configured for {channel.mention} 💗", ACCENT, "🔗  ✧  🌸  ✧  💗")

    async def media_channel(self, interaction: discord.Interaction):
        channel = self.media_select.values[0]
        await update_config(self.guild_id, media_channel_id=channel.id)
        await interaction.response.defer()
        await self.refresh_after_save(interaction)
        await animate_interaction_success(interaction, "Media Channel Saved!", f"Image and video posts are now configured for {channel.mention} 🖼️", ACCENT, "🖼️  ✧  🌸  ✧  💗")

    async def count_channel(self, interaction: discord.Interaction):
        channel = self.count_select.values[0]
        await update_config(self.guild_id, count_channel_id=channel.id)
        await interaction.response.defer()
        await self.refresh_after_save(interaction)
        await animate_interaction_success(interaction, "Counting Channel Saved!", f"Counting is now configured for {channel.mention} 🔢", ACCENT, "🔢  ✧  🌸  ✧  💗")

    @discord.ui.button(label="Invite Links ON/OFF", emoji="🔗", style=discord.ButtonStyle.primary, row=3)
    async def toggle_link(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await get_config(self.guild_id)
        if not cfg["link_channel_id"]:
            return await interaction.response.send_message("Select the invite-link channel first 💗", ephemeral=True)
        state = 0 if cfg["link_enabled"] else 1
        await update_config(self.guild_id, link_enabled=state)
        await interaction.response.defer()
        await self.refresh_after_save(interaction)
        await animate_interaction_success(interaction, "Invite Link Guard Updated!", f"Invite-only protection is now **{'ON' if state else 'OFF'}** 🔗", ACCENT, "🔗  ✧  🛡️  ✧  💗")

    @discord.ui.button(label="Media ON/OFF", emoji="🖼️", style=discord.ButtonStyle.primary, row=3)
    async def toggle_media(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await get_config(self.guild_id)
        if not cfg["media_channel_id"]:
            return await interaction.response.send_message("Select the image/video channel first 💗", ephemeral=True)
        state = 0 if cfg["media_enabled"] else 1
        await update_config(self.guild_id, media_enabled=state)
        await interaction.response.defer()
        await self.refresh_after_save(interaction)
        await animate_interaction_success(interaction, "Media Guard Updated!", f"Image/video-only protection is now **{'ON' if state else 'OFF'}** 🖼️", ACCENT, "🖼️  ✧  🛡️  ✧  💗")

    @discord.ui.button(label="Counting ON/OFF", emoji="🔢", style=discord.ButtonStyle.primary, row=3)
    async def toggle_count(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await get_config(self.guild_id)
        if not cfg["count_channel_id"]:
            return await interaction.response.send_message("Select the counting channel first 💗", ephemeral=True)
        state = 0 if cfg["count_enabled"] else 1
        await update_config(self.guild_id, count_enabled=state)
        await interaction.response.defer()
        await self.refresh_after_save(interaction)
        await animate_interaction_success(interaction, "Counting Guard Updated!", f"Counting rules are now **{'ON' if state else 'OFF'}** 🔢", ACCENT, "🔢  ✧  🛡️  ✧  💗")

    @discord.ui.button(label="Refresh", emoji="🔄", style=discord.ButtonStyle.secondary, row=4)
    async def refresh_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.refresh(interaction)


count_locks: dict[int, asyncio.Lock] = {}


async def handle_message(message: discord.Message):
    if message.guild is None or message.author.bot:
        return
    cfg = await get_config(message.guild.id)
    channel_id = message.channel.id
    mode = None
    if cfg["link_enabled"] and cfg["link_channel_id"] == channel_id:
        mode = "link"
    elif cfg["media_enabled"] and cfg["media_channel_id"] == channel_id:
        mode = "media"
    elif cfg["count_enabled"] and cfg["count_channel_id"] == channel_id:
        mode = "count"
    if not mode:
        return

    # Moderators can still post operational notices and help manage the channel.
    if moderator_bypass_allowed(
        mode,
        message.author.guild_permissions.manage_messages,
        message.author.guild_permissions.manage_guild,
    ):
        return

    allowed = False
    if mode == "link":
        allowed = valid_invite_message(message.content)
    elif mode == "media":
        allowed = valid_media_message(message.content, message.attachments)
    elif mode == "count":
        lock = count_locks.setdefault(message.guild.id, asyncio.Lock())
        async with lock:
            cfg = await get_config(message.guild.id)
            expected = int(cfg["count_next"] or 1)
            last_user = cfg["count_last_user"]
            allowed = valid_count_message(
                message.content, len(message.attachments), expected, last_user, message.author.id
            )
            if allowed:
                await save_count_state(message.guild.id, expected + 1, message.author.id)
        # Release the per-guild count lock before Discord API calls and the
        # temporary notice delay, so the next valid count isn't held up 3.5s.
        if allowed:
            try:
                await message.add_reaction("✅")
            except discord.HTTPException:
                log.debug("Could not add count success reaction to message %s", message.id)
            success_embed = discord.Embed(
                title="୨୧ CUTIE • Count Accepted! ✨",
                description=(
                    f"Thanks, **{message.author.display_name}**! 💗\n\n"
                    f"**{expected}** ･ﾟ✧\n"
                    "૮ ˶ᵔ ᵕ ᵔ˶ ა  Perfect counting!\n"
                    "Thank you for counting with love. Love you! 💕"
                ),
                color=ACCENT,
            )
            success_embed.set_thumbnail(url=message.author.display_avatar.url)
            success_embed.set_footer(text="✨ Count verified • Next number is ready ✨")
            try:
                notice = await message.channel.send(embed=success_embed)
                await asyncio.sleep(3.5)
                await notice.delete()
            except discord.HTTPException:
                log.debug("Could not send or clean up count success notice in channel %s", channel_id)
        else:
            try:
                await message.delete()
            except discord.HTTPException:
                log.warning("Could not delete invalid counting message %s in guild %s", message.id, message.guild.id)
        return
    if not allowed:
        try:
            await message.delete()
        except discord.HTTPException:
            log.warning("Could not delete invalid %s message %s in guild %s", mode, message.id, message.guild.id)


async def setup(bot):
    await init_db()
    group = app_commands.Group(name="channelguard", description="CUTIE purpose-only channel controls")

    @group.command(name="setup", description="Open the three-channel ChannelGuard control panel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def channelguard_setup(interaction: discord.Interaction):
        cfg = await get_config(interaction.guild_id)
        await interaction.response.send_message(
            embed=panel_embed(cfg),
            view=ChannelGuardPanel(interaction.guild_id),
            ephemeral=True,
        )

    bot.tree.add_command(group)
