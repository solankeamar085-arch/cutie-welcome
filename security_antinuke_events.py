"""Audit-log based AntiNuke detection with conservative automatic responses."""
from __future__ import annotations
import logging
import time
import discord
from security_antinuke import RULES, get_rule_config, record_event_and_check_threshold
from security_staff import staff_permission_allowed
from security_whitelist import is_whitelisted

log = logging.getLogger("cutie.security.antinuke.events")
AUDIT_ACTIONS = {
    "channel_delete": discord.AuditLogAction.channel_delete,
    "channel_create": discord.AuditLogAction.channel_create,
    "role_delete": discord.AuditLogAction.role_delete,
    "role_create": discord.AuditLogAction.role_create,
    "member_ban": discord.AuditLogAction.ban,
    "member_kick": discord.AuditLogAction.kick,
    "webhook_create": discord.AuditLogAction.webhook_create,
    "bot_add": discord.AuditLogAction.bot_add,
    "dangerous_role": discord.AuditLogAction.member_role_update,
    "server_update": discord.AuditLogAction.guild_update,
}
AUTO_ACTIONS = {"alert", "timeout"}
# Quarantine role assignment is not isolation: channel permission overwrites
# and role-conflict handling are not implemented, so keep it manual-review.
MANUAL_REVIEW_ACTIONS = {"warn", "kick", "tempban", "ban", "strip_roles", "quarantine"}
HIGH_IMPACT_MANUAL = {"kick", "tempban", "ban", "strip_roles"}


async def _send_alert(guild: discord.Guild, config: dict, message: str):
    channel = guild.get_channel(config.get("alert_channel_id")) if config.get("alert_channel_id") else None
    if channel is None:
        from security import get_security_settings, LOG_CHANNEL_NAME
        settings = await get_security_settings(guild.id)
        channel = guild.get_channel(settings.get("log_channel_id")) if settings.get("log_channel_id") else None
        if channel is None:
            channel = discord.utils.get(guild.text_channels, name=LOG_CHANNEL_NAME)
    if isinstance(channel, discord.TextChannel):
        try:
            await channel.send(message[:1900], allowed_mentions=discord.AllowedMentions.none())
        except (discord.Forbidden, discord.HTTPException):
            log.exception("Could not send AntiNuke alert for guild %s", guild.id)


async def _recent_audit_actor(guild: discord.Guild, action: discord.AuditLogAction,
                              target_id: int | None, created_after: float):
    try:
        async for entry in guild.audit_logs(limit=6, action=action):
            entry_timestamp = entry.created_at.timestamp()
            # Audit logs can arrive a few seconds after the gateway event, but
            # never accept an arbitrarily newer entry as its supposed cause.
            if entry_timestamp < created_after - 8 or entry_timestamp > created_after + 5:
                continue
            if target_id is not None:
                target_matches = getattr(entry.target, "id", None) == target_id
                # Webhook audit entries may target the webhook itself; the
                # gateway event identifies the affected channel via .extra.
                extra_channel = getattr(getattr(entry, "extra", None), "channel", None)
                extra_channel_matches = (
                    action == discord.AuditLogAction.webhook_create
                    and getattr(extra_channel, "id", None) == target_id
                )
                # Guild-update audit targets are not a dependable guild ID
                # across discord.py/API versions. Don't infer an actor from ID.
                if action == discord.AuditLogAction.guild_update:
                    continue
                if not (target_matches or extra_channel_matches):
                    continue
            if entry.user is None:
                continue
            return entry.user, entry
    except (discord.Forbidden, discord.HTTPException):
        log.warning("Cannot read guild audit log for AntiNuke in guild %s", guild.id)
    except Exception:
        # Unexpected API/model errors must not crash the listener or allow
        # an unverified actor to be counted/punished.
        log.exception("Unexpected audit lookup failure for AntiNuke in guild %s", guild.id)
    return None, None


async def handle_detected_event(guild: discord.Guild, rule_key: str,
                                target_id: int | None, happened_at: float | None = None):
    config = await get_rule_config(guild.id, rule_key)
    if not config["enabled"]:
        return
    bot_member = guild.me
    if bot_member is None:
        return
    actor, audit_entry = await _recent_audit_actor(
        guild, AUDIT_ACTIONS[rule_key], target_id, happened_at or time.time())
    if actor is None or audit_entry is None:
        await _send_alert(guild, config,
            f"⚠️ AntiNuke detected {RULES[rule_key]}, but audit actor couldn't be verified. No punishment applied.")
        return
    if actor.id == guild.owner_id or actor.id == bot_member.id:
        return
    # Audit-log entry.user is often discord.User, not discord.Member. Resolve
    # the guild member before checking role exemptions or CUTIE staff profiles.
    actor_member = guild.get_member(actor.id)
    if actor_member is None:
        await _send_alert(guild, config,
            f"⚠️ AntiNuke detected {RULES[rule_key]} by {actor} (ID {actor.id}), but guild membership/roles couldn't be verified. No punishment applied.")
        return
    actor_role_ids = {role.id for role in actor_member.roles}
    if actor.id in config["exempt_member_ids"] or actor_role_ids.intersection(config["exempt_role_ids"]):
        return
    # Category whitelist exemptions are guild-scoped and checked before counters
    # or response actions. If storage is unavailable, exemption state is unknown:
    # alert and skip this event rather than count or punish the actor.
    try:
        if await is_whitelisted(guild.id, "antinuke", actor.id, actor_role_ids):
            return
    except Exception:
        log.exception("AntiNuke whitelist lookup failed in guild %s; skipping event safely", guild.id)
        await _send_alert(guild, config,
            "⚠️ AntiNuke whitelist could not be checked because storage is unavailable. This event was not counted and no punishment applied.")
        return
    triggered, count, config = await record_event_and_check_threshold(
        guild.id, rule_key, actor.id, happened_at or time.time())
    if not triggered:
        return
    authorized = await staff_permission_allowed(
        guild.id, actor.id, guild.owner_id,
        actor_role_ids, "antinuke.execute_response")
    if authorized:
        await _send_alert(guild, config,
            f"🛡️ AntiNuke threshold reached for trusted staff {actor_member} (ID {actor.id}) on {RULES[rule_key]} ({count}/{config['threshold']}). No automatic punishment.")
        return
    selected = set(config["punishments"])
    requested = selected & AUTO_ACTIONS
    manual = selected & (HIGH_IMPACT_MANUAL | MANUAL_REVIEW_ACTIONS)
    await _send_alert(
        guild, config,
        f"🚨 CUTIE AntiNuke alert\nRule: {RULES[rule_key]}\nActor: {actor.mention} (ID {actor.id})\n"
        f"Threshold: {count}/{config['threshold']} in {config['window_seconds']}s\n"
        f"Selected automatic actions: {', '.join(sorted(requested)) or 'alert only'}\n"
        f"Manual-review actions: {', '.join(sorted(manual)) or 'none'}\n"
        "Kick/ban/role-strip and quarantine are manual review only; assigning the quarantine role alone does not isolate a member."
    )
    if "timeout" in requested and actor_member is not None:
        if actor_member.id == guild.owner_id:
            await _send_alert(guild, config, "⚠️ Timeout skipped: target is the server owner.")
            return
        if actor_member.id == bot_member.id:
            await _send_alert(guild, config, "⚠️ Timeout skipped: target is CUTIE itself.")
            return
        if not bot_member.guild_permissions.moderate_members:
            await _send_alert(guild, config, "⚠️ CUTIE lacks Moderate Members; timeout skipped. Other configured safe actions will still be checked.")
        elif bot_member.top_role <= actor_member.top_role:
            await _send_alert(guild, config, "⚠️ Timeout skipped: CUTIE's highest role must be above the target's highest role.")
        else:
            try:
                from datetime import timedelta
                duration = min(max(config["timeout_seconds"], 60), 2419200)
                await actor_member.timeout(
                    discord.utils.utcnow() + timedelta(seconds=duration),
                    reason=f"CUTIE AntiNuke threshold: {rule_key}",
                )
            except (discord.Forbidden, discord.HTTPException):
                log.exception("AntiNuke timeout failed for actor %s in guild %s", actor.id, guild.id)
                await _send_alert(guild, config, "⚠️ Timeout action failed; check bot role hierarchy.")



async def on_channel_delete(channel: discord.abc.GuildChannel):
    await handle_detected_event(channel.guild, "channel_delete", channel.id)
async def on_channel_create(channel: discord.abc.GuildChannel):
    await handle_detected_event(channel.guild, "channel_create", channel.id)
async def on_role_delete(role: discord.Role):
    await handle_detected_event(role.guild, "role_delete", role.id)
async def on_role_create(role: discord.Role):
    await handle_detected_event(role.guild, "role_create", role.id)
async def on_member_ban(guild: discord.Guild, user: discord.User):
    await handle_detected_event(guild, "member_ban", user.id)
async def on_member_remove(member: discord.Member):
    # A member leaving is not necessarily a kick. Confirm a matching kick audit
    # entry for this exact target and event time before counting it as AntiNuke.
    actor, entry = await _recent_audit_actor(
        member.guild, discord.AuditLogAction.kick, member.id, time.time()
    )
    if actor is not None and entry is not None:
        await handle_detected_event(member.guild, "member_kick", member.id)
async def on_member_join(member: discord.Member):
    if member.bot:
        await handle_detected_event(member.guild, "bot_add", member.id)
DANGEROUS_ROLE_PERMISSIONS = (
    "administrator", "manage_guild", "manage_roles", "manage_channels",
    "ban_members", "kick_members", "manage_webhooks", "manage_messages",
)


def has_dangerous_added_role(before: discord.Member, after: discord.Member) -> bool:
    """Only flag newly assigned roles with meaningful server/moderation powers."""
    old_role_ids = {role.id for role in before.roles}
    for role in after.roles:
        if role.id in old_role_ids:
            continue
        if any(getattr(role.permissions, permission, False)
               for permission in DANGEROUS_ROLE_PERMISSIONS):
            return True
    return False


async def on_member_update(before: discord.Member, after: discord.Member):
    if has_dangerous_added_role(before, after):
        await handle_detected_event(after.guild, "dangerous_role", after.id)
async def on_guild_update(before: discord.Guild, after: discord.Guild):
    if before.name != after.name or before.verification_level != after.verification_level:
        await handle_detected_event(after, "server_update", after.id)
async def on_webhooks_update(channel: discord.abc.GuildChannel):
    # Discord's gateway event reports webhook changes, not specifically creates.
    # It can fire for edits/deletes too, so don't attribute it to webhook_create
    # or count/punish an actor from a merely nearby audit entry. Keep this rule
    # fail-closed until a create-specific event/target can be correlated safely.
    config = await get_rule_config(channel.guild.id, "webhook_create")
    if config["enabled"]:
        await _send_alert(
            channel.guild, config,
            "⚠️ AntiNuke observed a webhook change, but Discord's event doesn't distinguish create/edit/delete. No actor counted and no punishment applied. Check the audit log manually."
        )


def register_antinuke_listeners(bot):
    bot.add_listener(on_channel_delete, "on_guild_channel_delete")
    bot.add_listener(on_channel_create, "on_guild_channel_create")
    bot.add_listener(on_role_delete, "on_guild_role_delete")
    bot.add_listener(on_role_create, "on_guild_role_create")
    bot.add_listener(on_member_ban, "on_member_ban")
    bot.add_listener(on_member_remove, "on_member_remove")
    bot.add_listener(on_member_join, "on_member_join")
    bot.add_listener(on_member_update, "on_member_update")
    bot.add_listener(on_guild_update, "on_guild_update")
    bot.add_listener(on_webhooks_update, "on_webhooks_update")
