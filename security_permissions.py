"""CUTIE's backend-enforced security permission profiles.

Discord role permissions remain least-privilege. These profiles grant only CUTIE
feature access and are checked in code; they do not grant Discord permissions.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

LOW = "low"
MEDIUM = "medium"
MELIUM = "melium"
HIGH = "high"

# Stable permission keys for command/button/event checks.
PERMISSIONS = frozenset({
    "security.view_logs",
    "security.monitor",
    "security.auto_setup",
    "security.manage_staff",
    "security.lockdown",
    "moderation.warn",
    "moderation.timeout",
    "moderation.kick",
    "moderation.ban",
    "moderation.unban",
    "moderation.manage_cases",
    "automod.view",
    "automod.configure",
    "whitelist.view",
    "whitelist.manage",
    "antinuke.view",
    "antinuke.configure",
    "antinuke.execute_response",
})

# Safe defaults: no Discord Administrator/Manage Server/etc. permission is
# implied. High is still not the server owner and cannot edit owner safeguards.
PROFILE_PERMISSIONS = {
    LOW: frozenset({
        "security.view_logs", "security.monitor",
        "moderation.warn", "automod.view", "whitelist.view",
        "antinuke.view",
    }),
    MEDIUM: frozenset({
        "security.view_logs", "security.monitor",
        "moderation.warn", "moderation.timeout", "moderation.manage_cases",
        "automod.view", "whitelist.view",
        "antinuke.view",
    }),
    MELIUM: frozenset({
        "security.view_logs", "security.monitor",
        "moderation.warn", "moderation.timeout", "moderation.kick",
        "moderation.manage_cases", "automod.view", "automod.configure",
        "whitelist.view", "whitelist.manage", "antinuke.view",
        "antinuke.configure",
    }),
    HIGH: frozenset({
        "security.view_logs", "security.monitor", "security.auto_setup",
        "security.lockdown",
        "moderation.warn", "moderation.timeout", "moderation.kick",
        "moderation.ban", "moderation.unban", "moderation.manage_cases",
        "automod.view", "automod.configure",
        "whitelist.view", "whitelist.manage",
        "antinuke.view", "antinuke.configure", "antinuke.execute_response",
    }),
}

ROLE_PROFILE_KEYS = {
    "prime_security_role_id": MELIUM,
    "unbypassable_security_role_id": HIGH,
}


@dataclass(frozen=True)
class SecurityAccess:
    allowed: bool
    profile: str | None
    reason: str


def profile_permissions(profile: str | None) -> frozenset[str]:
    """Return the known permission set; unknown profiles fail closed."""
    return PROFILE_PERMISSIONS.get(profile or "", frozenset())


def permission_in_profile(profile: str | None, permission: str) -> bool:
    if permission not in PERMISSIONS:
        return False
    return permission in profile_permissions(profile)


def highest_profile(member_role_ids: Iterable[int], settings: dict) -> str | None:
    """Resolve configured security role IDs; High outranks Melium, etc.

    Quarantine is deliberately not a staff profile. It grants no security
    permissions and should be enforced by the quarantine feature separately.
    """
    role_ids = {int(role_id) for role_id in member_role_ids}
    if settings.get("unbypassable_security_role_id") and int(settings["unbypassable_security_role_id"]) in role_ids:
        return HIGH
    if settings.get("prime_security_role_id") and int(settings["prime_security_role_id"]) in role_ids:
        return MELIUM
    return None


def authorize_security_action(
    *,
    guild_owner_id: int,
    member_id: int,
    member_role_ids: Iterable[int],
    settings: dict,
    permission: str,
) -> SecurityAccess:
    """Owner-only bypass; all other users need an explicit configured profile.

    No Discord Administrator permission or role hierarchy is treated as an
    implicit bypass. Invalid/unknown permission names are denied.
    """
    if permission not in PERMISSIONS:
        return SecurityAccess(False, None, "unknown_permission")
    if member_id == guild_owner_id:
        return SecurityAccess(True, HIGH, "server_owner")
    profile = highest_profile(member_role_ids, settings)
    if permission_in_profile(profile, permission):
        return SecurityAccess(True, profile, "profile_grant")
    return SecurityAccess(False, profile, "missing_profile_permission")
