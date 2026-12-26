"""Owner-only CUTIE Staff Permission Manager UI and persisted assignments."""
import json
import logging

import aiosqlite
import discord
from success_messages import animate_interaction_success

from config import DB_PATH
from security_permissions import LOW, MEDIUM, MELIUM, HIGH, PERMISSIONS

log = logging.getLogger("cutie.security.staff")
PROFILE_CHOICES = (
    discord.SelectOption(label="Low", value=LOW, description="Basic logs, monitor, warn and view-only"),
    discord.SelectOption(label="Medium", value=MEDIUM, description="Low + timeout and case management"),
    discord.SelectOption(label="Melium", value=MELIUM, description="Medium + kick, Automod and whitelist configuration"),
    discord.SelectOption(label="High", value=HIGH, description="Highest staff tier; owner safeguards remain"),
)


async def init_staff_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cutie_security_staff_access (
                guild_id INTEGER NOT NULL,
                target_type TEXT NOT NULL CHECK(target_type IN ('role','member')),
                target_id INTEGER NOT NULL,
                profile TEXT NOT NULL CHECK(profile IN ('low','medium','melium','high')),
                custom_allow_json TEXT NOT NULL DEFAULT '[]',
                custom_deny_json TEXT NOT NULL DEFAULT '[]',
                updated_by INTEGER NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(guild_id, target_type, target_id)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cutie_security_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                actor_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                target_type TEXT,
                target_id INTEGER,
                details TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()


async def save_staff_assignment(guild_id: int, target_type: str, target_id: int,
                                profile: str, actor_id: int,
                                custom_allow: set[str] | None = None,
                                custom_deny: set[str] | None = None):
    if target_type not in {"role", "member"}:
        raise ValueError("Target must be a Discord role or member.")
    if any(not isinstance(value, int) or isinstance(value, bool) or value <= 0
           for value in (guild_id, target_id, actor_id)):
        raise ValueError("Guild, target and actor IDs must be positive integers.")
    if not isinstance(profile, str) or profile not in {LOW, MEDIUM, MELIUM, HIGH}:
        raise ValueError("Unknown profile; assignment denied.")
    if (custom_allow is not None and not isinstance(custom_allow, (set, frozenset))
            or custom_deny is not None and not isinstance(custom_deny, (set, frozenset))):
        raise ValueError("Custom permission overrides must be sets of permission keys.")
    custom_allow = set(custom_allow or ())
    custom_deny = set(custom_deny or ())
    if (any(not isinstance(key, str) for key in custom_allow | custom_deny)
            or not custom_allow <= PERMISSIONS or not custom_deny <= PERMISSIONS):
        raise ValueError("Unknown permission keys are not allowed.")
    # Deny wins over allow, even if a key accidentally appears in both sets.
    custom_allow -= custom_deny
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO cutie_security_staff_access
                (guild_id,target_type,target_id,profile,custom_allow_json,custom_deny_json,updated_by,updated_at)
            VALUES (?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id,target_type,target_id) DO UPDATE SET
                profile=excluded.profile,
                custom_allow_json=excluded.custom_allow_json,
                custom_deny_json=excluded.custom_deny_json,
                updated_by=excluded.updated_by,
                updated_at=CURRENT_TIMESTAMP
        """, (guild_id, target_type, target_id, profile,
              json.dumps(sorted(custom_allow)), json.dumps(sorted(custom_deny)), actor_id))
        await db.execute("""
            INSERT INTO cutie_security_audit(guild_id,actor_id,action,target_type,target_id,details)
            VALUES (?,?,?,?,?,?)
        """, (guild_id, actor_id, "staff_profile_saved", target_type, target_id,
              json.dumps({"profile": profile, "allow": sorted(custom_allow), "deny": sorted(custom_deny)})))
        await db.commit()


async def list_security_audit(guild_id: int, limit: int = 15):
    """Return recent staff-profile security audit entries for one guild only."""
    if type(guild_id) is not int or guild_id <= 0:
        raise ValueError("Guild ID must be a positive integer.")
    if type(limit) is not int or not 1 <= limit <= 25:
        raise ValueError("Audit limit must be between 1 and 25.")
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id,actor_id,action,target_type,target_id,details,created_at "
            "FROM cutie_security_audit WHERE guild_id=? ORDER BY id DESC LIMIT ?",
            (guild_id, limit),
        )
        rows = await cur.fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            details = json.loads(item.get("details") or "{}")
        except (TypeError, json.JSONDecodeError):
            details = {"note": "Audit details could not be decoded"}
        if not isinstance(details, dict):
            details = {"note": "Audit details have an invalid format"}
        item["details"] = details
        result.append(item)
    return result


async def get_staff_assignment(guild_id: int, target_type: str, target_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM cutie_security_staff_access WHERE guild_id=? AND target_type=? AND target_id=?",
            (guild_id, target_type, target_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def remove_staff_assignment(guild_id: int, target_type: str, target_id: int, actor_id: int):
    if target_type not in {"role", "member"}:
        raise ValueError("Target must be a Discord role or member.")
    if any(not isinstance(value, int) or isinstance(value, bool) or value <= 0
           for value in (guild_id, target_id, actor_id)):
        raise ValueError("Guild, target and actor IDs must be positive integers.")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM cutie_security_staff_access WHERE guild_id=? AND target_type=? AND target_id=?",
                         (guild_id, target_type, target_id))
        await db.execute("""
            INSERT INTO cutie_security_audit(guild_id,actor_id,action,target_type,target_id,details)
            VALUES (?,?,?,?,?,?)
        """, (guild_id, actor_id, "staff_profile_removed", target_type, target_id, "{}"))
        await db.commit()


async def staff_permission_allowed(guild_id: int, member_id: int, guild_owner_id: int,
                                  member_role_ids: set[int], permission: str) -> bool:
    """Resolve persisted member/role assignments and custom overrides fail-closed.

    Use this guard at the start of every CUTIE security command, button, and
    automated staff-only action. Server owner remains the sole safety bypass.
    """
    if permission not in PERMISSIONS:
        return False
    # Reject malformed IDs/role collections before building a parameterized query.
    # bool is an int subclass in Python, so explicitly reject it as a Discord ID.
    if any(not isinstance(value, int) or isinstance(value, bool) or value <= 0
           for value in (guild_id, member_id, guild_owner_id)):
        return False
    if not isinstance(member_role_ids, (set, frozenset)):
        return False
    if any(not isinstance(role_id, int) or isinstance(role_id, bool) or role_id <= 0
           for role_id in member_role_ids):
        return False
    if member_id == guild_owner_id:
        return True
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT target_type,target_id,profile,custom_allow_json,custom_deny_json "
                "FROM cutie_security_staff_access WHERE guild_id=? AND "
                "((target_type='member' AND target_id=?) OR (target_type='role' AND target_id IN (%s)))"
                % (",".join("?" for _ in member_role_ids) or "NULL"),
                (guild_id, member_id, *sorted(member_role_ids)))
            rows = [dict(row) for row in await cur.fetchall()]
    except aiosqlite.Error:
        # Permission lookup must fail closed when storage is unavailable/corrupt.
        log.exception("Staff permission lookup failed; denying security action")
        return False
    if not rows:
        return False
    # A direct member profile overrides the inherited role profile. Without a
    # member assignment, the strongest matching role profile is used.
    # Custom overrides from every applicable assignment are combined: any
    # explicit deny wins globally, while an explicit allow can grant a known
    # permission outside the selected profile.
    # Validate every persisted row before using any grant. Corrupt DB data must
    # never turn an otherwise denied action into an exception or a grant.
    tier_order = {"low": 1, "medium": 2, "melium": 3, "high": 4}
    parsed_overrides = []
    for row in rows:
        if row["profile"] not in tier_order:
            return False
        try:
            allow = json.loads(row["custom_allow_json"] or "[]")
            deny = json.loads(row["custom_deny_json"] or "[]")
        except (TypeError, json.JSONDecodeError):
            return False
        if (not isinstance(allow, list) or not isinstance(deny, list)
                or any(not isinstance(key, str) for key in allow + deny)
                or not set(allow) <= PERMISSIONS or not set(deny) <= PERMISSIONS):
            return False
        parsed_overrides.append((set(allow), set(deny)))

    member_rows = [row for row in rows if row["target_type"] == "member"]
    role_rows = [row for row in rows if row["target_type"] == "role"]
    # A direct member profile overrides inherited role profiles. Role/member
    # custom overrides remain cumulative, and explicit deny wins globally.
    selected_profile_rows = member_rows or role_rows
    profile = max((row["profile"] for row in selected_profile_rows),
                  key=lambda p: tier_order[p], default=None)
    from security_permissions import permission_in_profile
    allowed = permission_in_profile(profile, permission)
    all_denies = set()
    all_allows = set()
    for allow, deny in parsed_overrides:
        all_denies.update(deny)
        all_allows.update(allow)
    if permission in all_denies:
        return False
    if permission in all_allows:
        return True
    return allowed


def _decode_assignment_state(existing):
    """Load saved panel state safely; malformed rows never crash an interaction."""
    if not existing:
        return MEDIUM, set(), set()
    profile = existing.get("profile")
    try:
        allow = json.loads(existing.get("custom_allow_json") or "[]")
        deny = json.loads(existing.get("custom_deny_json") or "[]")
    except (TypeError, json.JSONDecodeError):
        log.warning("Malformed staff override JSON while loading panel; resetting editable UI state")
        return MEDIUM, set(), set()
    if (profile not in {LOW, MEDIUM, MELIUM, HIGH}
            or not isinstance(allow, list) or not isinstance(deny, list)
            or any(not isinstance(key, str) for key in allow + deny)
            or not set(allow) <= PERMISSIONS or not set(deny) <= PERMISSIONS):
        log.warning("Invalid staff assignment data while loading panel; resetting editable UI state")
        return MEDIUM, set(), set()
    return profile, set(allow) - set(deny), set(deny)


class StaffPermissionManager(discord.ui.View):
    """Private owner-only panel; selecting a target and profile saves an assignment."""
    def __init__(self, guild_id: int, owner_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.owner_id = owner_id
        self.target_type = None
        self.target_id = None
        self.profile = MEDIUM
        self.custom_allow = set()
        self.custom_deny = set()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This panel belongs to another server 💗", ephemeral=True)
            return False
        if interaction.user.id != self.owner_id or interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message("Only the server owner can change CUTIE staff access 💗", ephemeral=True)
            return False
        return True

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="Choose a staff role…", min_values=1, max_values=1, row=0)
    async def role_select(self, interaction: discord.Interaction, select: discord.ui.RoleSelect):
        selected_role = select.values[0]
        if selected_role.id == interaction.guild.default_role.id:
            return await interaction.response.send_message("@everyone cannot be assigned a CUTIE staff profile 💗", ephemeral=True)
        self.target_type, self.target_id = "role", selected_role.id
        existing = await get_staff_assignment(self.guild_id, "role", self.target_id)
        self.profile, self.custom_allow, self.custom_deny = _decode_assignment_state(existing)
        self.selected_permission = None
        await interaction.response.send_message(f"Selected role: {selected_role.mention}. Existing profile loaded if valid. Choose tier/overrides and Save 💗", ephemeral=True)

    @discord.ui.select(cls=discord.ui.UserSelect, placeholder="Or choose one staff member…", min_values=1, max_values=1, row=1)
    async def member_select(self, interaction: discord.Interaction, select: discord.ui.UserSelect):
        selected_member = select.values[0]
        self.target_type, self.target_id = "member", selected_member.id
        existing = await get_staff_assignment(self.guild_id, "member", self.target_id)
        self.profile, self.custom_allow, self.custom_deny = _decode_assignment_state(existing)
        self.selected_permission = None
        await interaction.response.send_message(f"Selected member: {selected_member.mention}. Existing profile loaded if valid. Choose tier/overrides and Save 💗", ephemeral=True)

    @discord.ui.select(placeholder="Choose permission tier…", options=list(PROFILE_CHOICES), min_values=1, max_values=1, row=2)
    async def profile_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.profile = select.values[0]
        await interaction.response.send_message(f"Profile selected: **{self.profile.title()}**. Save to apply 💗", ephemeral=True)

    @discord.ui.select(placeholder="Choose one individual permission override…", options=[discord.SelectOption(label=p, value=p) for p in sorted(PERMISSIONS)], min_values=1, max_values=1, row=3)
    async def permission_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.selected_permission = select.values[0]
        await interaction.response.send_message(f"Selected override: `{self.selected_permission}`. Choose Allow or Deny below; deny takes priority 💗", ephemeral=True)

    @discord.ui.button(label="Allow Selected", emoji="✅", style=discord.ButtonStyle.success, row=4)
    async def allow_selected(self, interaction: discord.Interaction, button: discord.ui.Button):
        permission = getattr(self, "selected_permission", None)
        if not permission:
            return await interaction.response.send_message("Select a permission first 💗", ephemeral=True)
        self.custom_allow.add(permission)
        self.custom_deny.discard(permission)
        await interaction.response.send_message(f"Added explicit Allow for `{permission}` (remember to Save Assignment) 💗", ephemeral=True)

    @discord.ui.button(label="Deny Selected", emoji="⛔", style=discord.ButtonStyle.danger, row=4)
    async def deny_selected(self, interaction: discord.Interaction, button: discord.ui.Button):
        permission = getattr(self, "selected_permission", None)
        if not permission:
            return await interaction.response.send_message("Select a permission first 💗", ephemeral=True)
        self.custom_deny.add(permission)
        self.custom_allow.discard(permission)
        await interaction.response.send_message(f"Added explicit Deny for `{permission}` (remember to Save Assignment) 💗", ephemeral=True)

    @discord.ui.button(label="Save Assignment", emoji="💾", style=discord.ButtonStyle.success, row=4)
    async def save_assignment(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.target_type or not self.target_id:
            return await interaction.response.send_message("First select a role or member 💗", ephemeral=True)
        try:
            await save_staff_assignment(self.guild_id, self.target_type, self.target_id,
                                        self.profile, interaction.user.id,
                                        self.custom_allow, self.custom_deny)
        except (aiosqlite.Error, OSError):
            log.exception("Failed to save staff permission assignment for guild %s target %s:%s",
                          self.guild_id, self.target_type, self.target_id)
            return await interaction.response.send_message(
                "Couldn't save the staff assignment because the database is unavailable. No success was recorded; check host logs and retry after resolving the issue 💗",
                ephemeral=True)
        target = interaction.guild.get_role(self.target_id) if self.target_type == "role" else interaction.guild.get_member(self.target_id)
        target_label = target.mention if target else f"{self.target_type} ID {self.target_id}"
        await animate_interaction_success(interaction, "Staff Profile Saved!", f"🎀 Saved **{self.profile.title()}** profile for {target_label}.\nPermission assignment is stored and audit-logged. Bot action handlers must call the permission guard before granting any action 💗", 0xF4B8D7, "🛡️  ✧  🎀  ✧  💗")

    @discord.ui.button(label="Remove Assignment", emoji="🗑️", style=discord.ButtonStyle.danger, row=4)
    async def remove_assignment(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.target_type or not self.target_id:
            return await interaction.response.send_message("First select a role or member 💗", ephemeral=True)
        try:
            await remove_staff_assignment(self.guild_id, self.target_type, self.target_id, interaction.user.id)
        except (aiosqlite.Error, OSError):
            log.exception("Failed to remove staff permission assignment for guild %s target %s:%s",
                          self.guild_id, self.target_type, self.target_id)
            return await interaction.response.send_message(
                "Couldn't remove the staff assignment because the database is unavailable. No success was recorded; check host logs and retry after resolving the issue 💗",
                ephemeral=True)
        await animate_interaction_success(interaction, "Staff Assignment Removed!", "Assignment removed and recorded in the security audit log 💗", 0xF4B8D7, "🧹  ✧  🛡️  ✧  💗")
