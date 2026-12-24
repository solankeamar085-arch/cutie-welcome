"""Read-only CUTIE server security scan command.

The scan reports configuration and Discord permission risks only. It never changes
roles, channels, permissions, protection settings, or member state automatically.
"""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from security import get_security_settings
from security_automod import RULES, get_all_automod_configs
from security_antinuke import RULES as ANTINUKE_RULES, get_rule_config


DANGEROUS_ROLE_PERMISSIONS = (
    "administrator", "manage_guild", "manage_roles", "manage_channels",
    "ban_members", "kick_members", "manage_webhooks",
)


def role_risks(role_permissions) -> list[str]:
    """Return dangerous permission names present in a role permission object."""
    return [name for name in DANGEROUS_ROLE_PERMISSIONS if bool(getattr(role_permissions, name, False))]


def has_dangerous_role_findings(findings) -> bool:
    return any(title.startswith("Powerful role:") for _, title, _ in findings)


def cleaned_role_permissions(role_permissions) -> discord.Permissions:
    """Copy permissions and turn off only the configured dangerous permission flags."""
    updated_permissions = discord.Permissions(role_permissions.value)
    for permission_name in role_risks(role_permissions):
        setattr(updated_permissions, permission_name, False)
    return updated_permissions


async def remove_dangerous_role_permissions(guild) -> tuple[int, list[str]]:
    """Remove only the scanned high-impact permissions from editable non-managed roles."""
    me = guild.me
    if me is None or not me.guild_permissions.manage_roles:
        raise PermissionError("CUTIE needs Manage Roles to repair dangerous role permissions.")
    changed = 0
    skipped = []
    for role in guild.roles:
        if role.is_default() or role.managed:
            continue
        risks = role_risks(role.permissions)
        if not risks:
            continue
        if role >= me.top_role:
            skipped.append(f"{role.name}: role is at or above CUTIE's highest role")
            continue
        updated_permissions = cleaned_role_permissions(role.permissions)
        try:
            await role.edit(permissions=updated_permissions, reason="CUTIE Security Scan • owner/admin confirmed dangerous permission repair")
            changed += 1
        except discord.Forbidden:
            skipped.append(f"{role.name}: Discord denied role edit (check bot permissions/hierarchy)")
        except discord.HTTPException:
            skipped.append(f"{role.name}: Discord API error while editing role")
    return changed, skipped


class ConfirmDangerousFixView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=60)
        self.guild_id = guild_id

    @discord.ui.button(label="Confirm • Remove Dangerous Permissions", style=discord.ButtonStyle.danger, emoji="🛡️")
    async def confirm_fix(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None or guild.id != self.guild_id:
            return await interaction.response.send_message("Use this confirmation in the original server.", ephemeral=True)
        if interaction.user.id != guild.owner_id and not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Server Owner or Manage Server permission required.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            changed, skipped = await remove_dangerous_role_permissions(guild)
            summary = f"🛡️ **Repair finished**\\nRoles updated: **{changed}**\\nOnly dangerous permissions from the scan list were removed."
            if skipped:
                summary += "\\n\\n**Skipped / errors:**\\n" + "\\n".join(f"• {item}" for item in skipped[:10])
            await interaction.followup.send(summary, ephemeral=True)
        except PermissionError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
        except Exception:
            import logging
            logging.getLogger("cutie.security.scan").exception("Dangerous role permission repair failed for guild %s", guild.id)
            await interaction.followup.send("Repair failed safely. Check host logs and Discord role permissions.", ephemeral=True)
        self.stop()


class DangerousFixPromptView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=60)
        self.guild_id = guild_id

    @discord.ui.button(label="Review & Confirm Fix", style=discord.ButtonStyle.danger, emoji="⚠️")
    async def prompt_fix(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None or guild.id != self.guild_id:
            return await interaction.response.send_message("Use this button in the original server.", ephemeral=True)
        if interaction.user.id != guild.owner_id and not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Server Owner or Manage Server permission required.", ephemeral=True)
        if guild.me is None or not guild.me.guild_permissions.manage_roles:
            return await interaction.response.send_message("CUTIE needs Manage Roles to repair role permissions.", ephemeral=True)
        await interaction.response.send_message(
            "This will remove **only** these high-impact permissions from editable, non-managed roles: **Administrator, Manage Server, Manage Roles, Manage Channels, Ban Members, Kick Members, Manage Webhooks**.\\n\\nLow/medium findings and all other role permissions will remain untouched. Roles at/above CUTIE's top role will be skipped. This may affect legitimate staff workflows. Confirm only if you approve.",
            view=ConfirmDangerousFixView(guild.id), ephemeral=True,
        )


def scan_embed(guild, findings: list[tuple[str, str, str]]) -> discord.Embed:
    """Build a compact report. Each finding is (severity, title, detail)."""
    colors = {"CRITICAL": 0xD9534F, "WARNING": 0xE8B45B, "INFO": 0x78A6D8, "PASS": 0x79C99A}
    counts = {key: sum(severity == key for severity, _, _ in findings)
              for key in ("CRITICAL", "WARNING", "INFO", "PASS")}
    embed = discord.Embed(
        title="🛡️ CUTIE • Security Scan Report",
        description=(
            f"Server: **{discord.utils.escape_markdown(guild.name)}**\n"
            f"🔴 Critical: **{counts['CRITICAL']}** · 🟠 Warnings: **{counts['WARNING']}** · "
            f"🔵 Info: **{counts['INFO']}** · 🟢 Passed: **{counts['PASS']}**\n\n"
            "Scan is read-only until you choose the Dangerous Permissions Fix button."
        ),
        color=discord.Color(colors["CRITICAL"] if counts["CRITICAL"] else colors["WARNING"] if counts["WARNING"] else colors["PASS"]),
    )
    if not findings:
        embed.add_field(name="No findings", value="No checks produced findings. This is not a guarantee of complete server security.", inline=False)
    for severity, title, detail in findings[:20]:
        emoji = {"CRITICAL": "🔴", "WARNING": "🟠", "INFO": "🔵", "PASS": "🟢"}.get(severity, "⚪")
        embed.add_field(name=f"{emoji} {severity} • {title}"[:256], value=detail[:1024], inline=False)
    if len(findings) > 20:
        embed.set_footer(text=f"Showing first 20 of {len(findings)} findings. Scan is a configuration/permission snapshot, not a penetration test.")
    else:
        embed.set_footer(text="CUTIE • Read-only configuration scan • Not a penetration test")
    return embed


async def run_security_scan(guild) -> list[tuple[str, str, str]]:
    findings = []
    me = guild.me
    if me is None:
        findings.append(("CRITICAL", "Bot member unavailable", "CUTIE's server member record could not be read."))
    else:
        perms = me.guild_permissions
        required = ("view_channel", "send_messages", "embed_links", "read_message_history")
        missing = [name.replace("_", " ").title() for name in required if not getattr(perms, name, False)]
        if missing:
            findings.append(("WARNING", "Bot permissions incomplete", "Missing: " + ", ".join(missing)))
        else:
            findings.append(("PASS", "Bot basic permissions", "View, send, embed and history permissions are present."))
        if not perms.manage_roles:
            findings.append(("WARNING", "Manage Roles unavailable", "Role assignment and some protection actions may fail."))
        if not perms.manage_channels:
            findings.append(("INFO", "Manage Channels unavailable", "Security Auto Setup may be unable to create or secure its log channel."))
        top_role = me.top_role
        if any(role >= top_role for role in guild.roles if role != guild.default_role and role.permissions.administrator):
            findings.append(("WARNING", "Bot role hierarchy", "At least one Administrator role is at or above CUTIE's highest role; role-based actions may be blocked."))

    dangerous = []
    for role in guild.roles:
        if role.is_default() or role.managed:
            continue
        risks = role_risks(role.permissions)
        if risks:
            dangerous.append((role, risks))
    if dangerous:
        for role, risks in dangerous[:8]:
            findings.append(("WARNING" if "administrator" not in risks else "CRITICAL",
                f"Powerful role: {role.name}", "Permissions: " + ", ".join(r.replace("_", " ") for r in risks)))
        if len(dangerous) > 8:
            findings.append(("INFO", "Additional powerful roles", f"{len(dangerous) - 8} more roles have elevated permissions; report limited to first 8."))
    else:
        findings.append(("PASS", "Elevated role permission check", "No non-managed roles with the scanned high-impact permissions were found."))

    try:
        settings = await get_security_settings(guild.id)
        channel = guild.get_channel(int(settings["log_channel_id"])) if settings.get("log_channel_id") else None
        if not isinstance(channel, discord.TextChannel):
            findings.append(("WARNING", "Security log channel missing", "Run Security Auto Setup in /security, then review its privacy permissions."))
        else:
            default_view = channel.permissions_for(guild.default_role).view_channel
            if default_view:
                findings.append(("CRITICAL", "Security logs visible to @everyone", f"{channel.mention} is visible to the default role. Review channel/category overwrites."))
            else:
                findings.append(("PASS", "Security log privacy", f"{channel.mention} denies view access to @everyone. Review staff/administrator access separately."))
    except Exception:
        findings.append(("WARNING", "Security setup couldn't be read", "Database or channel lookup failed; check host logs. No changes were made."))

    try:
        automod = await get_all_automod_configs(guild.id)
        enabled = sum(bool(cfg.get("enabled")) for cfg in automod.values())
        findings.append(("INFO", "Automod configuration", f"{enabled}/{len(RULES)} rules are saved as enabled. This checks configuration, not whether each event handler is healthy."))
    except Exception:
        findings.append(("WARNING", "Automod configuration unavailable", "Could not read saved rules; check database/host logs."))

    try:
        anti = {key: await get_rule_config(guild.id, key) for key in ANTINUKE_RULES}
        enabled = sum(bool(cfg.get("enabled")) for cfg in anti.values())
        findings.append(("INFO", "AntiNuke configuration", f"{enabled}/{len(ANTINUKE_RULES)} rules are saved as enabled. This does not prove live event detection or response."))
    except Exception:
        findings.append(("WARNING", "AntiNuke configuration unavailable", "Could not read saved rules; check database/host logs."))

    findings.append(("INFO", "Scan coverage", "Checks selected Discord permissions, elevated roles, security-log visibility and saved protection toggles. It does not scan message history, external integrations, code vulnerabilities or all server settings."))
    return findings


@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.command(name="security-scan", description="Run a read-only CUTIE server security configuration scan")
async def security_scan(interaction: discord.Interaction):
    if interaction.guild is None:
        return await interaction.response.send_message("Use this command inside a server.", ephemeral=True)
    if interaction.user.id != interaction.guild.owner_id and not interaction.user.guild_permissions.manage_guild:
        return await interaction.response.send_message("Server Owner or Manage Server permission required.", ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        findings = await run_security_scan(interaction.guild)
        report = scan_embed(interaction.guild, findings)
        if has_dangerous_role_findings(findings):
            await interaction.followup.send(
                embed=report,
                view=DangerousFixPromptView(interaction.guild.id),
                ephemeral=True,
            )
        else:
            # discord.py rejects view=None; omit the parameter when no fix
            # prompt is needed so clean scans still return their report.
            await interaction.followup.send(embed=report, ephemeral=True)
    except Exception:
        import logging
        logging.getLogger("cutie.security.scan").exception("Security scan failed for guild %s", interaction.guild.id)
        await interaction.followup.send("Security scan failed safely. No settings were changed; check host logs and retry.", ephemeral=True)


def register_command(bot: commands.Bot):
    bot.tree.add_command(security_scan)
