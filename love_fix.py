"""LOVE dangerous-role permission scanner and guarded fixer.

The module never edits @everyone, managed roles, the guild owner, or roles at/above
LOVE's highest role. Auto-fix is limited to eligible roles and only clears the
seven Discord permission flags (Manage Permissions is covered by Manage Roles).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Iterable

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from config import DB_PATH

log = logging.getLogger("love.fix")

DANGEROUS_PERMISSIONS = (
    ("administrator", "Administrator"),
    ("manage_guild", "Manage Server"),
    ("manage_roles", "Manage Roles / permission overrides"),
    ("manage_channels", "Manage Channels"),
    ("ban_members", "Ban Members"),
    ("kick_members", "Kick Members"),
    ("manage_webhooks", "Manage Webhooks"),
)
PERMISSION_NAMES = dict(DANGEROUS_PERMISSIONS)


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS love_fix_settings (
                guild_id INTEGER PRIMARY KEY,
                auto_fix INTEGER NOT NULL DEFAULT 0,
                log_channel_id INTEGER,
                last_scan_at TEXT
            )
        """)
        await db.commit()


async def get_settings(guild_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT auto_fix, log_channel_id, last_scan_at FROM love_fix_settings WHERE guild_id = ?",
            (guild_id,),
        )
        row = await cur.fetchone()
    if row is None:
        return {"auto_fix": False, "log_channel_id": None, "last_scan_at": None}
    return {"auto_fix": bool(row["auto_fix"]), "log_channel_id": row["log_channel_id"], "last_scan_at": row["last_scan_at"]}


async def save_settings(guild_id: int, *, auto_fix: bool | None = None,
                        log_channel_id: int | None = None, set_channel: bool = False,
                        last_scan_at: str | None = None) -> None:
    current = await get_settings(guild_id)
    enabled = current["auto_fix"] if auto_fix is None else bool(auto_fix)
    channel_id = log_channel_id if set_channel else current["log_channel_id"]
    scanned = last_scan_at if last_scan_at is not None else current["last_scan_at"]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO love_fix_settings (guild_id, auto_fix, log_channel_id, last_scan_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                auto_fix=excluded.auto_fix,
                log_channel_id=excluded.log_channel_id,
                last_scan_at=excluded.last_scan_at
        """, (guild_id, int(enabled), channel_id, scanned))
        await db.commit()


def risky_permissions(role: discord.Role) -> tuple[str, ...]:
    return tuple(label for attr, label in DANGEROUS_PERMISSIONS if getattr(role.permissions, attr, False))


def role_protection_reason(guild: discord.Guild, role: discord.Role,
                           bot_member: discord.Member | None) -> str | None:
    if role.is_default():
        return "@everyone is protected"
    if role.managed:
        return "managed/integration role"
    owner = guild.get_member(guild.owner_id)
    if role in getattr(owner, "roles", ()) or guild.owner_id in {member.id for member in role.members}:
        return "role is assigned to the server owner"
    if bot_member is not None and role in bot_member.roles:
        return "role is assigned to LOVE; bot permissions are protected"
    if bot_member is None:
        return "LOVE's member record is unavailable"
    if role >= bot_member.top_role:
        return "role is at or above LOVE's highest role"
    return None


async def clear_dangerous_permissions(role: discord.Role) -> tuple[str, ...]:
    found = risky_permissions(role)
    if not found:
        return ()
    updated = discord.Permissions(role.permissions.value)
    for attr, _label in DANGEROUS_PERMISSIONS:
        if getattr(updated, attr, False):
            setattr(updated, attr, False)
    await role.edit(permissions=updated, reason="LOVE /love-fix: remove monitored dangerous permissions")
    return found


def scan_roles(guild: discord.Guild) -> list[tuple[discord.Role, tuple[str, ...]]]:
    return [(role, risky_permissions(role)) for role in guild.roles if risky_permissions(role)]


async def scan_and_report(
    guild: discord.Guild,
    *,
    auto_fix: bool,
    approved_role_ids: Iterable[int] = (),
    batch_size: int = 2,
    batch_delay: float = 1.0,
    progress_callback=None,
) -> tuple[list[str], list[tuple[discord.Role, tuple[str, ...]]]]:
    """Scan roles and, when enabled, edit eligible roles in small safe batches."""
    approved = set(approved_role_ids)
    lines: list[str] = []
    findings = scan_roles(guild)
    safe_batch_size = max(1, min(int(batch_size), 2))
    for index, (role, permissions) in enumerate(findings, start=1):
        # Recheck protection immediately before every edit.
        reason = role_protection_reason(guild, role, guild.me)
        if reason:
            lines.append(f"🔒 **{discord.utils.escape_markdown(role.name)}** — {', '.join(permissions)} · Skipped: {reason}")
        elif auto_fix or role.id in approved:
            try:
                removed = await clear_dangerous_permissions(role)
                lines.append(f"✅ **{discord.utils.escape_markdown(role.name)}** — removed: {', '.join(removed) or 'none; already clear'}")
            except (discord.Forbidden, discord.HTTPException) as exc:
                log.warning("Could not fix role %s in guild %s: %s", role.id, guild.id, exc)
                lines.append(f"⚠️ **{discord.utils.escape_markdown(role.name)}** — could not edit (check LOVE's Manage Roles permission and role hierarchy)")
        else:
            lines.append(f"⚠️ **{discord.utils.escape_markdown(role.name)}** — {', '.join(permissions)} · Approval required")

        if auto_fix and index % safe_batch_size == 0:
            if progress_callback is not None:
                await progress_callback(list(lines), index, len(findings))
            if index < len(findings) and batch_delay > 0:
                await asyncio.sleep(batch_delay)

    if auto_fix and findings and len(findings) % safe_batch_size:
        if progress_callback is not None:
            await progress_callback(list(lines), len(findings), len(findings))
    return lines, findings


def report_embed(guild: discord.Guild, lines: list[str], *, title: str = "୨୧ LOVE • Permission Scan") -> discord.Embed:
    embed = discord.Embed(
        title=title,
        description="\n".join(lines)[:3900] if lines else "✅ No monitored dangerous permissions found.",
        color=discord.Color(0xF4B8D7),
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text=f"LOVE Security • {guild.name}")
    return embed


class RoleApprovalView(discord.ui.View):
    def __init__(self, guild: discord.Guild, findings: list[tuple[discord.Role, tuple[str, ...]]]):
        super().__init__(timeout=300)
        self.guild = guild
        self.findings = findings
        for role, _permissions in findings:
            if role_protection_reason(guild, role, guild.me):
                continue
            button = discord.ui.Button(
                label=f"Approve: {role.name[:45]}",
                style=discord.ButtonStyle.danger,
                custom_id=f"lovefix:approve:{role.id}",
            )
            button.callback = self._approval_callback(role.id)
            self.add_item(button)
            if len(self.children) >= 25:
                break

    def _approval_callback(self, role_id: int):
        async def callback(interaction: discord.Interaction):
            if not interaction.user.guild_permissions.manage_guild:
                await interaction.response.send_message("Manage Server permission is required.", ephemeral=True)
                return
            role = self.guild.get_role(role_id)
            if role is None:
                await interaction.response.send_message("That role no longer exists.", ephemeral=True)
                return
            reason = role_protection_reason(self.guild, role, self.guild.me)
            if reason:
                await interaction.response.send_message(f"LOVE cannot edit this role: {reason}.", ephemeral=True)
                return
            try:
                removed = await clear_dangerous_permissions(role)
            except (discord.Forbidden, discord.HTTPException):
                await interaction.response.send_message("Could not edit this role. Check LOVE's role hierarchy and Manage Roles permission.", ephemeral=True)
                return
            result_line = f"✅ **{discord.utils.escape_markdown(role.name)}** — approved fix removed: {', '.join(removed) or 'nothing; permissions may already be clear'}"
            await interaction.response.send_message(
                f"୨୧ Updated **{discord.utils.escape_markdown(role.name)}**. Removed: {', '.join(removed) or 'nothing; permissions may already be clear'}.",
                ephemeral=True,
            )
            await send_log_report(self.guild, [result_line])
        return callback


class LogChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, guild_id: int):
        super().__init__(
            placeholder="Select permission scan log channel",
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            min_values=1, max_values=1, row=0,
        )
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is required.", ephemeral=True)
            return
        channel = self.values[0]
        await save_settings(self.guild_id, log_channel_id=channel.id, set_channel=True)
        await interaction.response.send_message(f"୨୧ Logs channel saved: {channel.mention}", ephemeral=True)


async def send_fix_report(interaction: discord.Interaction, guild: discord.Guild,
                          lines: list[str],
                          findings: list[tuple[discord.Role, tuple[str, ...]]],
                          *, auto_fix: bool) -> None:
    """Send the Fix Now result without passing an invalid None view."""
    report = report_embed(guild, lines)
    if auto_fix:
        await interaction.followup.send(embed=report, ephemeral=True)
    else:
        eligible = [
            role for role, _permissions in findings
            if role_protection_reason(guild, role, guild.me) is None
        ]
        if eligible:
            approval_view = RoleApprovalView(guild, findings)
            await interaction.followup.send(
                embed=report,
                view=approval_view,
                ephemeral=True,
            )
        else:
            if findings:
                lines = list(lines) + [
                    "ℹ️ **No approval buttons available:** every flagged role is protected "
                    "(managed/integration, owner-assigned, LOVE-assigned, or above LOVE's role). "
                    "Discord does not allow LOVE to edit managed integration roles."
                ]
                report = report_embed(guild, lines)
            await interaction.followup.send(embed=report, ephemeral=True)
    await send_log_report(guild, lines)


class LoveFixPanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.add_item(LogChannelSelect(guild_id))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("You need Manage Server permission to use this panel.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Loading Auto Fix…", style=discord.ButtonStyle.secondary, row=1)
    async def auto_fix_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        enabled = not settings["auto_fix"]
        await save_settings(self.guild_id, auto_fix=enabled)
        button.label = "Auto Fix: ON" if enabled else "Auto Fix: OFF"
        button.style = discord.ButtonStyle.success if enabled else discord.ButtonStyle.secondary
        await interaction.response.edit_message(embed=await panel_embed(interaction.guild), view=self)

    @discord.ui.button(label="Fix Now", style=discord.ButtonStyle.danger, emoji="🛡️", row=1)
    async def fix_now_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async def update_progress(progress_lines: list[str], processed: int, total: int) -> None:
            progress = list(progress_lines)
            progress.append(f"⏳ Processed {processed}/{total} flagged roles. Checking the next small batch…")
            await interaction.edit_original_response(
                embed=report_embed(interaction.guild, progress, title="୨୧ LOVE • Fixing Permissions")
            )

        # A deliberate Fix Now click authorizes a one-time safe cleanup even when
        # scheduled Auto Fix is OFF. The toggle only controls scheduled automatic fixes.
        lines, findings = await scan_and_report(
            interaction.guild,
            auto_fix=True,
            batch_size=2,
            batch_delay=1.0,
            progress_callback=update_progress,
        )
        await save_settings(self.guild_id, last_scan_at=discord.utils.utcnow().isoformat())
        await send_fix_report(
            interaction,
            interaction.guild,
            lines,
            findings,
            auto_fix=True,
        )


async def panel_embed(guild: discord.Guild) -> discord.Embed:
    settings = await get_settings(guild.id)
    channel = guild.get_channel(settings["log_channel_id"]) if settings["log_channel_id"] else None
    embed = discord.Embed(
        title="୨୧ LOVE • Permission Protection",
        description=(
            "Scan roles for risky permissions and review the results.\n\n"
            f"**Auto Fix:** {'🟢 ON' if settings['auto_fix'] else '⚪ OFF'}\n"
            f"**Logs:** {channel.mention if channel else 'Not selected'}\n"
            "**Schedule:** Every 24 hours while LOVE is online"
        ),
        color=discord.Color(0xF4B8D7),
    )
    embed.set_footer(text="Auto Fix only edits eligible roles; protected roles are never changed.")
    return embed


async def send_log_report(guild: discord.Guild, lines: list[str]) -> None:
    settings = await get_settings(guild.id)
    channel = guild.get_channel(settings["log_channel_id"]) if settings["log_channel_id"] else None
    if isinstance(channel, (discord.TextChannel, discord.Thread)):
        try:
            await channel.send(embed=report_embed(guild, lines, title="୨୧ LOVE • 24h Permission Report"))
        except discord.HTTPException:
            log.exception("Failed to send /love-fix report for guild %s", guild.id)


async def scheduled_scans(bot: commands.Bot) -> None:
    await bot.wait_until_ready()
    while not bot.is_closed():
        for guild in list(bot.guilds):
            try:
                settings = await get_settings(guild.id)
                lines, _ = await scan_and_report(guild, auto_fix=settings["auto_fix"])
                await save_settings(guild.id, last_scan_at=discord.utils.utcnow().isoformat())
                await send_log_report(guild, lines)
            except Exception:
                log.exception("Scheduled LOVE permission scan failed for guild %s", guild.id)
        await asyncio.sleep(24 * 60 * 60)


def register_commands(bot: commands.Bot) -> None:
    @bot.tree.command(name="love-fix", description="Scan and safely manage dangerous role permissions")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def love_fix(interaction: discord.Interaction):
        settings = await get_settings(interaction.guild_id)
        view = LoveFixPanel(interaction.guild_id)
        view.auto_fix_button.label = "Auto Fix: ON" if settings["auto_fix"] else "Auto Fix: OFF"
        view.auto_fix_button.style = discord.ButtonStyle.success if settings["auto_fix"] else discord.ButtonStyle.secondary
        await interaction.response.send_message(
            embed=await panel_embed(interaction.guild),
            view=view,
            ephemeral=True,
        )
