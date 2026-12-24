"""CUTIE's private six-channel audit and moderation log system."""

import asyncio
import logging
from datetime import datetime, timezone

import aiosqlite
import discord
from success_messages import animate_interaction_success
from discord import app_commands

from config import DB_PATH

log = logging.getLogger("cutie.audit_logs")
CATEGORY_NAME = "CUTIE SECURITY LOGS"
CHANNELS = {
    "messages": ("message-logs", "Message edits/deletions and bulk deletes"),
    "members": ("member-role-logs", "Member joins/leaves and role assignment changes"),
    "voice": ("voice-logs", "Voice joins, moves, disconnects, mute and deafen state"),
    "moderation": ("moderation-logs", "Kick, ban, unban, timeout and moderation command activity"),
    "server": ("server-change-logs", "Role, channel and server configuration changes"),
    "cutie": ("cutie-action-logs", "CUTIE command usage and bot/security action records"),
}
ACCENT = 0xECA9D2
MAX_TEXT = 900


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cutie_audit_log_settings (
                guild_id INTEGER PRIMARY KEY,
                category_id INTEGER,
                messages_channel_id INTEGER,
                members_channel_id INTEGER,
                voice_channel_id INTEGER,
                moderation_channel_id INTEGER,
                server_channel_id INTEGER,
                cutie_channel_id INTEGER,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()


async def get_log_settings(guild_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM cutie_audit_log_settings WHERE guild_id = ?", (guild_id,)
        )
        row = await cur.fetchone()
    return dict(row) if row else {"guild_id": guild_id, "category_id": None, **{
        f"{key}_channel_id": None for key in CHANNELS
    }}


async def save_log_settings(guild_id: int, category_id: int, channel_ids: dict[str, int]):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO cutie_audit_log_settings
                (guild_id, category_id, messages_channel_id, members_channel_id,
                 voice_channel_id, moderation_channel_id, server_channel_id, cutie_channel_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                category_id=excluded.category_id,
                messages_channel_id=excluded.messages_channel_id,
                members_channel_id=excluded.members_channel_id,
                voice_channel_id=excluded.voice_channel_id,
                moderation_channel_id=excluded.moderation_channel_id,
                server_channel_id=excluded.server_channel_id,
                cutie_channel_id=excluded.cutie_channel_id,
                updated_at=CURRENT_TIMESTAMP
        """, (guild_id, category_id, *(channel_ids[key] for key in CHANNELS)))
        await db.commit()


def _safe_text(value, limit=MAX_TEXT):
    value = str(value or "").replace("@everyone", "@\u200beveryone").replace("@here", "@\u200bhere")
    return value[:limit] + ("…" if len(value) > limit else "")


async def send_log(guild: discord.Guild, key: str, title: str, description: str,
                  *, color=ACCENT, fields=None):
    try:
        cfg = await get_log_settings(guild.id)
        channel_id = cfg.get(f"{key}_channel_id")
        if not channel_id:
            log.warning("Audit log channel is not configured: guild=%s key=%s; run /imp logs.", guild.id, key)
            return
        channel = guild.get_channel(int(channel_id))
        if not isinstance(channel, discord.TextChannel):
            log.warning("Configured audit log channel is missing or inaccessible: guild=%s key=%s channel_id=%s; run /imp logs to repair.", guild.id, key, channel_id)
            return
        embed = discord.Embed(
            title=_safe_text(title, 250),
            description=_safe_text(description, 3500),
            color=color,
            timestamp=datetime.now(timezone.utc),
        )
        for name, value in (fields or []):
            embed.add_field(name=_safe_text(name, 250), value=_safe_text(value, 1000) or "—", inline=False)
        embed.set_footer(text="CUTIE • Security Audit Logs")
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, discord.HTTPException):
        log.warning("Could not send %s audit log for guild %s", key, guild.id)
    except Exception:
        log.exception("Audit logger failed for guild %s / %s", guild.id, key)


def panel_embed(cfg):
    embed = discord.Embed(
        title="୨୧ CUTIE • SECURITY LOGS STUDIO",
        description=(
            f"Private audit category: **{CATEGORY_NAME}**\n"
            "Create or repair six separate channels. CUTIE will route each event type to its own channel. "
            "Only the server owner and CUTIE are granted visibility by default; add trusted staff permissions "
            "to the category yourself if needed. 💗"
        ),
        color=ACCENT,
    )
    for key, (name, purpose) in CHANNELS.items():
        channel_id = cfg.get(f"{key}_channel_id")
        embed.add_field(name=f"#{name}", value=f"{purpose}\n" + (f"<#{channel_id}>" if channel_id else "Not created yet"), inline=False)
    embed.set_footer(text="Logs begin after setup; Discord cannot provide historical events retroactively.")
    return embed


class SecurityLogsPanel(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    async def interaction_check(self, interaction):
        if interaction.guild_id != self.guild_id or interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message("🔐 Only this server's owner can create or manage CUTIE Security Logs.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Create / Repair 6 Log Channels", emoji="🛡️", style=discord.ButtonStyle.success)
    async def create_logs(self, interaction, button):
        guild = interaction.guild
        me = guild.me
        if me is None or not me.guild_permissions.manage_channels:
            return await interaction.response.send_message("CUTIE needs Manage Channels permission to create the private log category and channels.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        cfg = await get_log_settings(guild.id)
        category = guild.get_channel(int(cfg.get("category_id") or 0)) if cfg.get("category_id") else None
        if not isinstance(category, discord.CategoryChannel):
            category = discord.utils.get(guild.categories, name=CATEGORY_NAME)

        # Never tighten permissions on a shared category containing unrelated channels.
        if category and any(child.name not in {spec[0] for spec in CHANNELS.values()} for child in category.channels):
            category = None

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False, send_messages=False, read_message_history=False),
            me: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True, read_message_history=True),
        }
        if guild.owner:
            overwrites[guild.owner] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        if category is None:
            category = await guild.create_category(
                CATEGORY_NAME, overwrites=overwrites,
                reason="CUTIE Security Logs Studio: create dedicated private audit category",
            )
        else:
            await category.edit(overwrites={**category.overwrites, **overwrites},
                                reason="CUTIE Security Logs Studio: secure dedicated category")

        channel_ids = {}
        created, reused, errors = [], [], []
        for key, (name, purpose) in CHANNELS.items():
            existing_id = cfg.get(f"{key}_channel_id")
            channel = guild.get_channel(int(existing_id)) if existing_id else None
            if not isinstance(channel, discord.TextChannel) or channel.category_id != category.id:
                channel = discord.utils.get(category.text_channels, name=name)
            try:
                if channel:
                    # Dedicated log channels inherit the private category's access
                    # rules; remove any stale per-channel grants that could leak logs.
                    await channel.edit(category=category, topic=f"CUTIE private audit channel • {purpose}",
                                      overwrites={},
                                      reason="CUTIE Security Logs Studio: repair private log channel")
                    reused.append(name)
                else:
                    channel = await guild.create_text_channel(
                        name, category=category, topic=f"CUTIE private audit channel • {purpose}",
                        overwrites={}, reason="CUTIE Security Logs Studio: create private audit channel",
                    )
                    created.append(name)
                channel_ids[key] = channel.id
            except (discord.Forbidden, discord.HTTPException) as exc:
                errors.append(f"{name}: {type(exc).__name__}")
        if len(channel_ids) == len(CHANNELS):
            await save_log_settings(guild.id, category.id, channel_ids)
        result = f"🛡️ Category: **{category.name}**\n✨ Created: **{len(created)}**\n♻️ Reused / repaired: **{len(reused)}**\n📚 Saved channels: **{len(channel_ids)}/6**"
        if errors:
            result += "\n⚠️ Failed: " + ", ".join(errors)
        result += "\n🔒 Private by default: server owner + CUTIE. Give trusted staff read-only access manually if desired."
        await animate_interaction_success(interaction, "Security Log Channels Ready! 🛡️", result, 0xA7D8F4, "🛡️  ✧  📚  ✧  🔒")
        if len(channel_ids) == len(CHANNELS):
            await send_log(
                guild, "cutie", "🛡️ Security Logs Created / Repaired",
                f"Server owner: {interaction.user.mention} ({interaction.user.id})\nCategory: {category.mention}\nCreated: {len(created)}\nRepaired / reused: {len(reused)}\nSaved log channels: {len(channel_ids)}/6",
            )

    @discord.ui.button(label="Refresh Panel", emoji="🔄", style=discord.ButtonStyle.secondary)
    async def refresh_panel(self, interaction, button):
        await interaction.response.edit_message(embed=panel_embed(await get_log_settings(self.guild_id)), view=self)


async def _audit_actor(guild, action, target_id, *, max_age=15):
    try:
        async for entry in guild.audit_logs(limit=15, action=action):
            if entry.target and getattr(entry.target, "id", None) == target_id:
                age = (discord.utils.utcnow() - entry.created_at).total_seconds()
                if age <= max_age:
                    return entry.user, entry.reason
    except (discord.Forbidden, discord.HTTPException):
        return None, None
    return None, None


async def setup(bot):
    await init_db()

    async def on_raw_message_delete(payload):
        guild = bot.get_guild(payload.guild_id) if payload.guild_id else None
        channel = guild.get_channel(payload.channel_id) if guild else None
        cached = payload.cached_message
        if guild is None or channel is None:
            log.warning("Raw message delete could not resolve guild/channel: guild=%s channel=%s", payload.guild_id, payload.channel_id)
            return
        if cached and cached.author.bot:
            return
        author = f"{cached.author.mention} ({cached.author.id})" if cached else "Unknown / uncached"
        content = cached.content if cached else "[Message was not cached; content unavailable]"
        attachments = "\n".join(a.url for a in cached.attachments) if cached else "Unavailable (uncached)"
        await send_log(guild, "messages", "🗑️ Message Deleted",
                       f"Author: {author}\nChannel: {channel.mention}\nMessage ID: {payload.message_id}\nJump link: https://discord.com/channels/{guild.id}/{channel.id}/{payload.message_id}",
                       fields=[("Deleted content", content or "[No text content]"), ("Attachments", attachments or "None")])

    async def on_raw_bulk_message_delete(payload):
        guild = bot.get_guild(payload.guild_id) if payload.guild_id else None
        channel = guild.get_channel(payload.channel_id) if guild else None
        if guild is None or channel is None:
            log.warning("Raw bulk delete could not resolve guild/channel: guild=%s channel=%s", payload.guild_id, payload.channel_id)
            return
        ids = list(payload.message_ids)
        await send_log(guild, "messages", "🗑️ Bulk Messages Deleted",
                       f"Channel: {channel.mention}\nMessages: {len(ids)}\nMessage IDs (first 30): " + ", ".join(str(message_id) for message_id in ids[:30]))

    async def on_raw_message_edit(payload):
        guild = bot.get_guild(payload.guild_id) if payload.guild_id else None
        channel = guild.get_channel(payload.channel_id) if guild else None
        cached = payload.cached_message
        after_content = payload.data.get("content")
        if guild is None or channel is None or after_content is None:
            return
        if cached and cached.author.bot:
            return
        before_content = cached.content if cached else "[Before text unavailable (uncached)]"
        if cached and before_content == after_content:
            return
        author = f"{cached.author.mention} ({cached.author.id})" if cached else "Unknown / uncached"
        await send_log(guild, "messages", "✏️ Message Edited",
                       f"Author: {author}\nChannel: {channel.mention}\nMessage ID: {payload.message_id}\nJump link: https://discord.com/channels/{guild.id}/{channel.id}/{payload.message_id}",
                       fields=[("Before", before_content or "[empty]"), ("After", after_content or "[empty]")])

    async def on_member_update(before, after):
        if before.guild is None:
            return
        added = [r.mention for r in after.roles if r not in before.roles]
        removed = [r.mention for r in before.roles if r not in after.roles]
        if added or removed:
            # Discord audit entries may arrive just after the gateway role update.
            await asyncio.sleep(0.6)
            actor, reason = await _audit_actor(after.guild, discord.AuditLogAction.member_role_update, after.id)
            await send_log(after.guild, "members", "🎭 Member Role Assignment Changed",
                           f"Member: {after.mention} ({after.id})\nChanged by: {actor.mention if actor else 'Unknown / self-assigned'}\nReason: {reason or 'No reason provided'}",
                           fields=[("Roles added", ", ".join(added) or "None"), ("Roles removed", ", ".join(removed) or "None")])
        if before.nick != after.nick:
            await send_log(after.guild, "members", "📝 Member Nickname Changed",
                           f"Member: {after.mention} ({after.id})\nBefore: {before.nick or before.name}\nAfter: {after.nick or after.name}")
        if before.timed_out_until != after.timed_out_until:
            state = "Timeout applied / extended" if after.timed_out_until else "Timeout removed / expired"
            await send_log(after.guild, "moderation", "⏳ Member Timeout Changed",
                           f"Member: {after.mention} ({after.id})\nAction: {state}\nUntil: {after.timed_out_until or 'Not timed out'}",
                           color=0xE67E22)

    async def on_member_join(member):
        await send_log(member.guild, "members", "📥 Member Joined",
                       f"Member: {member.mention} ({member.id})\nAccount created: {discord.utils.format_dt(member.created_at, style='R')}")

    async def on_member_remove(member):
        # Give Discord's audit log a moment to publish a matching kick entry.
        await asyncio.sleep(1)
        actor, reason = await _audit_actor(member.guild, discord.AuditLogAction.kick, member.id)
        if actor:
            await send_log(member.guild, "moderation", "👢 Member Kicked",
                           f"Target: {member} ({member.id})\nModerator: {actor.mention} ({actor.id})\nReason: {reason or 'No reason provided'}", color=0xE67E22)
        else:
            await send_log(member.guild, "members", "📤 Member Left",
                           f"Member: {member} ({member.id})\nCould be a voluntary leave or kick; Discord audit entry wasn't available.")

    async def on_member_ban(guild, user):
        await asyncio.sleep(0.8)
        actor, reason = await _audit_actor(guild, discord.AuditLogAction.ban, user.id)
        await send_log(guild, "moderation", "🔨 Member Banned",
                       f"Target: {user} ({user.id})\nModerator: {actor.mention if actor else 'Unknown'}\nReason: {reason or 'No reason provided'}", color=0xE74C3C)

    async def on_member_unban(guild, user):
        await asyncio.sleep(0.8)
        actor, reason = await _audit_actor(guild, discord.AuditLogAction.unban, user.id)
        await send_log(guild, "moderation", "♻️ Member Unbanned",
                       f"Target: {user} ({user.id})\nModerator: {actor.mention if actor else 'Unknown'}\nReason: {reason or 'No reason provided'}", color=0x2ECC71)

    async def on_voice_state_update(member, before, after):
        changes = []
        if before.channel != after.channel:
            changes.append(f"Channel: {before.channel.name if before.channel else 'Disconnected'} → {after.channel.name if after.channel else 'Disconnected'}")
        for label, old, new in (("Server mute", before.mute, after.mute), ("Server deafen", before.deaf, after.deaf),
                                ("Self mute", before.self_mute, after.self_mute), ("Self deafen", before.self_deaf, after.self_deaf),
                                ("Streaming", before.self_stream, after.self_stream), ("Camera", before.self_video, after.self_video)):
            if old != new:
                changes.append(f"{label}: {'ON' if new else 'OFF'}")
        if changes:
            await send_log(member.guild, "voice", "🔊 Voice State Changed",
                           f"Member: {member.mention} ({member.id})\n" + "\n".join(changes))

    async def on_guild_update(before, after):
        changes = []
        if before.name != after.name:
            changes.append(f"Server name: {before.name} → {after.name}")
        if before.icon != after.icon:
            changes.append("Server icon changed.")
        if before.verification_level != after.verification_level:
            changes.append(f"Verification level: {before.verification_level} → {after.verification_level}")
        if before.default_notifications != after.default_notifications:
            changes.append(f"Default notifications: {before.default_notifications} → {after.default_notifications}")
        if changes:
            await send_log(after, "server", "⚙️ Server Settings Updated", "\n".join(changes))

    async def on_guild_role_create(role):
        await send_log(role.guild, "server", "🎭 Role Created", f"Role: {role.name} ({role.id})")
    async def on_guild_role_delete(role):
        await send_log(role.guild, "server", "🗑️ Role Deleted", f"Role: {role.name} ({role.id})")
    async def on_guild_role_update(before, after):
        changes = []
        if before.name != after.name:
            changes.append(f"Name: {before.name} → {after.name}")
        if before.permissions != after.permissions:
            changes.append("Role permissions changed.")
        if before.color != after.color:
            changes.append(f"Color: {before.color} → {after.color}")
        if before.hoist != after.hoist or before.mentionable != after.mentionable:
            changes.append("Display / mention settings changed.")
        if changes:
            await send_log(after.guild, "server", "✏️ Role Updated", f"Role: {after.mention} ({after.id})\n" + "\n".join(changes))
    async def on_guild_channel_create(channel):
        if channel.guild:
            await send_log(channel.guild, "server", "📁 Channel Created", f"Channel: {channel.name} ({channel.id})")
    async def on_guild_channel_delete(channel):
        if channel.guild:
            await send_log(channel.guild, "server", "🗑️ Channel Deleted", f"Channel: {channel.name} ({channel.id})")
    async def on_guild_channel_update(before, after):
        changes = []
        if before.name != after.name:
            changes.append(f"Name: {before.name} → {after.name}")
        if before.category != after.category:
            changes.append(f"Category: {before.category} → {after.category}")
        if getattr(before, "overwrites", None) != getattr(after, "overwrites", None):
            changes.append("Channel permission overwrites changed.")
        if changes:
            await send_log(after.guild, "server", "✏️ Channel Updated", f"Channel: {after.mention} ({after.id})\n" + "\n".join(changes))

    async def on_app_command_completion(interaction, command):
        if not interaction.guild:
            return
        path = command.qualified_name
        if path.startswith(("moderate", "security", "case-", "channelguard", "protection", "dangerous", "imp")):
            await send_log(interaction.guild, "moderation", "🛡️ Moderation / Security Command Used",
                           f"Command: /{path}\nStaff: {interaction.user.mention} ({interaction.user.id})\nChannel: {interaction.channel.mention if interaction.channel else 'Unknown'}",
                           color=0xE67E22)
        else:
            await send_log(interaction.guild, "cutie", "✨ CUTIE Slash Command Used",
                           f"Command: /{path}\nMember: {interaction.user.mention} ({interaction.user.id})\nChannel: {interaction.channel.mention if interaction.channel else 'Unknown'}")

    async def on_command_completion(ctx):
        if not ctx.guild:
            return
        await send_log(ctx.guild, "cutie", "✨ CUTIE Prefix Command Used",
                       f"Command: {ctx.command.qualified_name if ctx.command else 'unknown'}\nMember: {ctx.author.mention} ({ctx.author.id})\nChannel: {ctx.channel.mention}")

    # add_listener preserves existing welcome/goodbye and other bot.py event handlers.
    for event_name in (
        "on_raw_message_delete", "on_raw_bulk_message_delete", "on_raw_message_edit",
        "on_member_update", "on_member_join", "on_member_remove",
        "on_member_ban", "on_member_unban", "on_voice_state_update",
        "on_guild_update", "on_guild_role_create", "on_guild_role_delete", "on_guild_role_update",
        "on_guild_channel_create", "on_guild_channel_delete", "on_guild_channel_update",
        "on_app_command_completion", "on_command_completion",
    ):
        bot.add_listener(locals()[event_name], event_name)

async def imp_logs_command(interaction: discord.Interaction):
    if interaction.guild is None:
        return await interaction.response.send_message("Use this command inside a server.", ephemeral=True)
    if interaction.user.id != interaction.guild.owner_id:
        return await interaction.response.send_message("🔐 Only the server owner can open this security logs setup panel.", ephemeral=True)
    await interaction.response.send_message(
        embed=panel_embed(await get_log_settings(interaction.guild_id)),
        view=SecurityLogsPanel(interaction.guild_id), ephemeral=True,
    )
