"""Read-only server permission scanner and guarded remediation UI for CUTIE.

This module is deliberately separate from security.py to avoid changing existing
security panels/commands. Scans are read-only; remediation requires a preview and
a second explicit confirmation.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import discord
from discord import app_commands

log = logging.getLogger("cutie.security.protection")

# Permissions which can materially expose a server or enable broad abuse.
DANGEROUS_ROLE_PERMISSIONS = {
    "administrator": ("Administrator", "Bypasses most Discord permission checks."),
    "manage_guild": ("Manage Server", "Can alter important server configuration."),
    "manage_roles": ("Manage Roles", "Can modify roles below the member's highest role."),
    "manage_channels": ("Manage Channels", "Can create, edit, or delete channels."),
    "manage_webhooks": ("Manage Webhooks", "Can create webhooks that may be abused for spam."),
    "ban_members": ("Ban Members", "Can permanently remove members from the server."),
    "kick_members": ("Kick Members", "Can remove members from the server."),
    "mention_everyone": ("Mention Everyone/Here", "Can notify large groups of members."),
    "manage_messages": ("Manage Messages", "Can delete other members' messages."),
}
CHANNEL_DANGEROUS = {
    "administrator", "manage_channels", "manage_roles", "manage_webhooks",
    "mention_everyone", "manage_messages",
}
SEVERITY = {
    "administrator": "CRITICAL",
    "manage_guild": "HIGH",
    "manage_roles": "HIGH",
    "manage_channels": "HIGH",
    "manage_webhooks": "HIGH",
    "ban_members": "HIGH",
    "kick_members": "HIGH",
    "mention_everyone": "HIGH",
    "manage_messages": "MEDIUM",
}


@dataclass(frozen=True)
class Finding:
    key: str
    target_kind: str
    target_id: int
    target_name: str
    permission: str
    severity: str
    source: str
    explanation: str
    recommendation: str

    @property
    def label(self) -> str:
        return f"{self.target_kind}: {self.target_name} • {self.permission.replace('_', ' ').title()} ({self.source})"


def scan_guild(
    guild: discord.Guild,
    *,
    roles: list[discord.Role] | None = None,
    channels: list[discord.abc.GuildChannel] | None = None,
    bot_member: discord.Member | None = None,
) -> list[Finding]:
    """Inspect role grants, channel overwrites, and CUTIE's effective permissions.

    Optional fetched snapshots let the post-remediation scan avoid relying only
    on the guild's cached roles, channels, and bot member permissions.
    """
    findings: list[Finding] = []
    roles = guild.roles if roles is None else roles
    channels = guild.channels if channels is None else channels
    bot_member = guild.me if bot_member is None else bot_member
    for role in roles:
        if role.is_default():
            # @everyone's base permissions affect every member. Report them
            # separately and read-only; they must never enter role auto-fix UI.
            for perm, (title, explanation) in DANGEROUS_ROLE_PERMISSIONS.items():
                if getattr(role.permissions, perm, False):
                    findings.append(Finding(
                        key=f"everyone:{guild.id}:{perm}", target_kind="@everyone base role",
                        target_id=role.id, target_name=role.name, permission=perm,
                        severity=SEVERITY[perm], source="base @everyone permission",
                        explanation=f"{title} is granted by the server's default role to all members. {explanation}",
                        recommendation=f"Review the server-wide {title} grant carefully; this affects every member and is report-only in CUTIE.",
                    ))
            continue
        if role.managed:
            continue
        for perm, (title, explanation) in DANGEROUS_ROLE_PERMISSIONS.items():
            if getattr(role.permissions, perm, False):
                findings.append(Finding(
                    key=f"role:{role.id}:{perm}", target_kind="Role",
                    target_id=role.id, target_name=role.name, permission=perm,
                    severity=SEVERITY[perm], source="server role permission",
                    explanation=explanation,
                    recommendation=f"Review {title} on {role.mention}; remove only if this role does not need it.",
                ))
    for channel in channels:
        for target, overwrite in channel.overwrites.items():
            # Do not flag member-level overwrites; scan role ACLs only.
            if not isinstance(target, discord.Role) or target.managed:
                continue
            # Include @everyone channel overrides in the read-only scan too;
            # these can expose permissions even when the base role is clean.
            for perm in CHANNEL_DANGEROUS:
                if getattr(overwrite, perm, None) is True:
                    title = DANGEROUS_ROLE_PERMISSIONS.get(perm, (perm, ""))[0]
                    findings.append(Finding(
                        key=f"channel:{channel.id}:role:{target.id}:{perm}",
                        target_kind="Channel", target_id=channel.id,
                        target_name=f"{channel.name} → {target.name}",
                        permission=perm, severity=SEVERITY.get(perm, "MEDIUM"),
                        source="channel role override",
                        explanation=f"{title} is explicitly allowed in this channel for role {target.name}.",
                        recommendation=f"Review the {title} allow-overwrite on {channel.mention} for {target.mention}.",
                    ))
    me = bot_member
    if me is not None:
        for perm, (title, explanation) in DANGEROUS_ROLE_PERMISSIONS.items():
            if getattr(me.guild_permissions, perm, False):
                findings.append(Finding(
                    key=f"bot:{guild.id}:{perm}", target_kind="CUTIE bot",
                    target_id=me.id, target_name=me.display_name, permission=perm,
                    severity=SEVERITY[perm], source="effective bot permission",
                    explanation=f"CUTIE currently has {title}. {explanation}",
                    recommendation=f"Only grant CUTIE {title} if its installed features truly require it.",
                ))
    return findings


def _remediation_preflight(bot_member: discord.Member | None, actor: discord.Member) -> bool:
    """Fail closed unless fresh Discord member snapshots authorize role edits."""
    return bool(
        bot_member is not None
        and bot_member.guild_permissions.manage_roles
        and actor.guild_permissions.manage_roles
    )


def _role_hierarchy_allows_edit(
    role: discord.Role,
    bot_top_role: discord.Role,
    actor_top_role: discord.Role,
) -> bool:
    """Discord requires target roles to be below both the bot and acting moderator."""
    return bool(
        not role.is_default()
        and not role.managed
        and role < bot_top_role
        and role < actor_top_role
    )


def _report_embed(guild: discord.Guild, findings: list[Finding], dangerous_only: bool = False) -> discord.Embed:
    filtered = [f for f in findings if f.severity in {"CRITICAL", "HIGH"}] if dangerous_only else findings
    critical = sum(f.severity == "CRITICAL" for f in filtered)
    high = sum(f.severity == "HIGH" for f in filtered)
    medium = sum(f.severity == "MEDIUM" for f in filtered)
    title = "CUTIE • Dangerous Permissions" if dangerous_only else "CUTIE • Protection Scan"
    embed = discord.Embed(
        title=title,
        description=f"Server: **{guild.name}**\nFindings: **{len(filtered)}** • Critical: **{critical}** • High: **{high}** • Medium: **{medium}**\n\nThis scan is read-only. A finding is a review recommendation, not proof of compromise.",
        color=discord.Color.red() if critical else discord.Color.orange() if high else discord.Color.green(),
        timestamp=discord.utils.utcnow(),
    )
    if not filtered:
        embed.add_field(name="✅ No flagged permissions", value="The scanner found no permissions in its current rule set.", inline=False)
    for finding in filtered[:12]:
        embed.add_field(
            name=f"[{finding.severity}] {finding.label}"[:256],
            value=f"{finding.explanation}\n**Recommended:** {finding.recommendation}"[:1024],
            inline=False,
        )
    eligible_count = sum(
        f.target_kind == "Role"
        and f.permission in DANGEROUS_ROLE_PERMISSIONS
        and f.severity != "CRITICAL"
        for f in findings
    )
    footer_parts = ["CUTIE Protection • Read-only permission audit"]
    if len(filtered) > 12:
        footer_parts.append(f"Report shows first 12 of {len(filtered)} findings")
    if eligible_count > 25:
        footer_parts.append(f"Fix selector lists first 25 of {eligible_count} eligible role findings")
    embed.set_footer(text=" • ".join(footer_parts)[:2048])
    return embed


class ProtectionFixView(discord.ui.View):
    """Opt-in role-permission remediation with preview and confirmation."""

    def __init__(self, guild: discord.Guild, findings: list[Finding], actor: discord.Member):
        super().__init__(timeout=180)
        self.guild = guild
        self.actor_id = actor.id
        self.findings = findings
        self.selected: set[str] = set()
        self.confirmed = False
        self.previewed = False
        self.previewed_selection: frozenset[str] = frozenset()
        # Only server role permission findings are eligible for this safe fix UI.
        self.eligible = {
            f.key: f for f in findings
            if f.target_kind == "Role"
            and f.permission in DANGEROUS_ROLE_PERMISSIONS
            and f.severity != "CRITICAL"
        }
        if self.eligible:
            self.add_item(ProtectionSelect(self))
        self.add_item(ProtectionPreviewButton(self))
        self.add_item(ProtectionConfirmButton(self))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.actor_id:
            await interaction.response.send_message("Only the person who started this scan can use its fix controls.", ephemeral=True)
            return False
        if not interaction.user.guild_permissions.manage_roles:
            await interaction.response.send_message("Manage Roles permission is required to change role permissions.", ephemeral=True)
            return False
        return True


class ProtectionSelect(discord.ui.Select):
    def __init__(self, parent: ProtectionFixView):
        self.parent_view = parent
        options = [discord.SelectOption(label=f.label[:100], value=f.key, description=f"{f.severity} • {f.permission}"[:100]) for f in list(parent.eligible.values())[:25]]
        super().__init__(placeholder="Select role permission findings to fix (max 15)", min_values=0, max_values=min(15, len(options)), options=options)

    async def callback(self, interaction: discord.Interaction):
        self.parent_view.selected = set(self.values)
        self.parent_view.previewed = False
        self.parent_view.previewed_selection = frozenset()
        await interaction.response.send_message(f"Selected **{len(self.values)}** role-permission finding(s). Click Preview before applying.", ephemeral=True)


class ProtectionPreviewButton(discord.ui.Button):
    def __init__(self, parent: ProtectionFixView):
        self.parent_view = parent
        super().__init__(label="Preview Selected Fixes", style=discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction):
        selected = [self.parent_view.eligible[k] for k in self.parent_view.selected if k in self.parent_view.eligible]
        if not selected:
            self.parent_view.previewed = False
            self.parent_view.previewed_selection = frozenset()
            await interaction.response.send_message("Select at least one eligible role finding first.", ephemeral=True)
            return
        lines = []
        for finding in selected[:15]:
            role = self.parent_view.guild.get_role(finding.target_id)
            if role is None or role.managed or role.is_default():
                lines.append(f"⚠️ Skip {finding.target_name}: role is missing, managed, or @everyone.")
            elif self.parent_view.guild.me and role >= self.parent_view.guild.me.top_role:
                lines.append(f"⚠️ Skip {role.mention}: role is at/above CUTIE's hierarchy.")
            else:
                lines.append(f"Will remove **{finding.permission}** only from {role.mention}.")
        self.parent_view.previewed = True
        self.parent_view.previewed_selection = frozenset(self.parent_view.selected)
        await interaction.response.send_message("**Fix preview (no changes made):**\n" + "\n".join(lines), ephemeral=True)


class ProtectionConfirmButton(discord.ui.Button):
    def __init__(self, parent: ProtectionFixView):
        self.parent_view = parent
        super().__init__(label="Confirm Fix Selected", style=discord.ButtonStyle.danger)

    async def callback(self, interaction: discord.Interaction):
        if not self.parent_view.selected or not self.parent_view.previewed or self.parent_view.selected != set(self.parent_view.previewed_selection):
            await interaction.response.send_message("Select findings, then click Preview before final confirmation.", ephemeral=True)
            return
        await interaction.response.send_message(
            "Final confirmation: this removes only the selected permission flags from eligible roles. "
            "It skips @everyone, managed roles, and roles at/above CUTIE. "
            "Use the button below to apply.",
            ephemeral=True,
            view=ProtectionApplyView(self.parent_view),
        )


class ProtectionApplyView(discord.ui.View):
    def __init__(self, parent: ProtectionFixView):
        super().__init__(timeout=60)
        self.parent_view = parent
        self.selected_snapshot = frozenset(parent.previewed_selection)
        self.applied = False

    @discord.ui.button(label="Apply Selected Changes", style=discord.ButtonStyle.danger)
    async def apply(self, interaction: discord.Interaction, button: discord.ui.Button):
        parent = self.parent_view
        if self.applied:
            await interaction.response.send_message("This confirmation has already been used. Run a fresh scan before applying more changes.", ephemeral=True)
            return
        self.applied = True
        if interaction.user.id != parent.actor_id or not interaction.user.guild_permissions.manage_roles:
            await interaction.response.send_message("Manage Roles permission is required to apply role changes.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        changed, skipped, errors = 0, 0, []
        try:
            # Refresh role and member snapshots before editing. Discord role.edit
            # submits the complete permission bitset, so stale role data could
            # revert unrelated permissions; stale bot hierarchy data could also
            # incorrectly permit an edit. Fail closed if either refresh fails.
            fresh_roles = {role.id: role for role in await parent.guild.fetch_roles()}
            fresh_bot_member = await parent.guild.fetch_member(parent.guild.me.id) if parent.guild.me else None
            fresh_actor = await parent.guild.fetch_member(interaction.user.id)
        except discord.HTTPException as exc:
            await interaction.followup.send(
                f"Could not refresh roles/member hierarchy safely; no changes were made ({type(exc).__name__}).",
                ephemeral=True,
            )
            return
        if not _remediation_preflight(fresh_bot_member, fresh_actor):
            await interaction.followup.send(
                "Fresh Discord snapshot verification failed: CUTIE and the actor both need Manage Roles; no changes were made. Run a new scan.",
                ephemeral=True,
            )
            return
        fresh_bot_top_role = fresh_bot_member.top_role
        fresh_actor_top_role = fresh_actor.top_role
        # Group selected flags by role so each role is edited only once. Discord
        # role.edit sends the entire permission bitset; repeated edits from a
        # stale snapshot could accidentally restore a flag removed in a prior edit.
        grouped: dict[int, set[str]] = {}
        for key in self.selected_snapshot:
            finding = parent.eligible.get(key)
            if finding is None:
                skipped += 1
                continue
            grouped.setdefault(finding.target_id, set()).add(finding.permission)
        for role_id, selected_permissions in grouped.items():
            role = fresh_roles.get(role_id)
            if role is None or not _role_hierarchy_allows_edit(role, fresh_bot_top_role, fresh_actor_top_role):
                skipped += len(selected_permissions)
                continue
            try:
                permissions = role.permissions
                removable = [perm for perm in selected_permissions if getattr(permissions, perm, False)]
                skipped += len(selected_permissions) - len(removable)
                if not removable:
                    continue
                for perm in removable:
                    setattr(permissions, perm, False)
                await role.edit(permissions=permissions, reason=f"CUTIE Protection confirmed fix by {interaction.user} ({interaction.user.id})")
                changed += len(removable)
            except (discord.Forbidden, discord.HTTPException) as exc:
                errors.append(f"{role.name}: {type(exc).__name__}")
        try:
            # Use fresh Discord API snapshots for the post-fix report instead of
            # relying only on cached guild roles/channels/member permissions.
            rescan_roles = await parent.guild.fetch_roles()
            rescan_channels = await parent.guild.fetch_channels()
            rescan_me = await parent.guild.fetch_member(parent.guild.me.id) if parent.guild.me else None
            fresh = scan_guild(
                parent.guild, roles=rescan_roles, channels=rescan_channels, bot_member=rescan_me
            )
            rescan_text = f"Fresh Discord API rescan found **{len(fresh)}** remaining findings."
        except discord.HTTPException as exc:
            rescan_text = f"Changes were processed, but fresh rescan could not complete ({type(exc).__name__}); run /protection again."
        await interaction.followup.send(
            f"**Protection fix complete**\nChanged: {changed} • Skipped: {skipped} • Failed: {len(errors)}\n"
            f"{rescan_text}\n" + ("Failures: " + ", ".join(errors[:5]) if errors else "No API errors reported."),
            ephemeral=True,
        )
        log.warning("Protection remediation guild=%s actor=%s changed=%s skipped=%s errors=%s",
                    parent.guild.id, interaction.user.id, changed, skipped, len(errors))


def register(bot: commands.Bot) -> None:
    @bot.tree.command(name="protection", description="Scan server roles, channel overrides and CUTIE permissions")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def protection(interaction: discord.Interaction):
        if not isinstance(interaction.guild, discord.Guild):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        findings = scan_guild(interaction.guild)
        await interaction.followup.send(
            embed=_report_embed(interaction.guild, findings),
            view=ProtectionFixView(interaction.guild, findings, interaction.user),
            ephemeral=True,
        )

    @bot.tree.command(name="dangerous", description="Show critical and high-risk server permissions")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def dangerous(interaction: discord.Interaction):
        if not isinstance(interaction.guild, discord.Guild):
            return
        findings = scan_guild(interaction.guild)
        await interaction.response.send_message(embed=_report_embed(interaction.guild, findings, True), ephemeral=True)
