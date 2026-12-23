"""CUTIE moderation case records: guild-scoped, validated, audit-friendly persistence."""
from __future__ import annotations
import json
import logging
from pathlib import Path
import aiosqlite
from config import DB_PATH

log = logging.getLogger("cutie.security.moderation")
CASE_STATUSES = {"open", "resolved"}
CASE_TYPES = {"warn", "timeout", "kick", "ban", "note", "automod", "antinuke"}

async def init_moderation_db():
    Path(DB_PATH).expanduser().parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS cutie_moderation_cases (
            case_id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            moderator_id INTEGER NOT NULL,
            case_type TEXT NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','resolved')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            resolved_by INTEGER,
            resolved_at TEXT,
            resolution_note TEXT NOT NULL DEFAULT ''
        )""")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_cutie_cases_guild_target ON cutie_moderation_cases(guild_id,target_id,case_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_cutie_cases_guild_status ON cutie_moderation_cases(guild_id,status,case_id)")
        await db.execute("""CREATE TABLE IF NOT EXISTS cutie_moderation_case_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
            case_id INTEGER NOT NULL, actor_id INTEGER NOT NULL, action TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.commit()

def _validate_ids(guild_id, target_id, moderator_id):
    for value in (guild_id, target_id, moderator_id):
        if type(value) is not int or value <= 0:
            raise ValueError("Guild, target and moderator IDs must be positive integers.")

async def create_case(guild_id: int, target_id: int, moderator_id: int, case_type: str, reason: str) -> int:
    _validate_ids(guild_id, target_id, moderator_id)
    if not isinstance(case_type, str) or case_type not in CASE_TYPES:
        raise ValueError("Unknown moderation case type.")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        raise ValueError("Reason must contain 1–1,000 characters.")
    reason = reason.strip()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("INSERT INTO cutie_moderation_cases(guild_id,target_id,moderator_id,case_type,reason) VALUES(?,?,?,?,?)",
            (guild_id,target_id,moderator_id,case_type,reason))
        case_id = cur.lastrowid
        await db.execute("INSERT INTO cutie_moderation_case_audit(guild_id,case_id,actor_id,action,details) VALUES(?,?,?,?,?)",
            (guild_id,case_id,moderator_id,"case_created",json.dumps({"target_id":target_id,"case_type":case_type,"reason":reason})))
        await db.commit()
    return int(case_id)

async def get_case(guild_id: int, case_id: int):
    if type(guild_id) is not int or guild_id <= 0 or type(case_id) is not int or case_id <= 0:
        raise ValueError("Invalid guild or case ID.")
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM cutie_moderation_cases WHERE guild_id=? AND case_id=?", (guild_id,case_id))
        row = await cur.fetchone()
    return dict(row) if row else None

async def list_cases(guild_id: int, target_id: int | None = None, status: str | None = None, limit: int = 10, offset: int = 0):
    if type(guild_id) is not int or guild_id <= 0:
        raise ValueError("Invalid guild ID.")
    if target_id is not None and (type(target_id) is not int or target_id <= 0):
        raise ValueError("Invalid target ID.")
    if status is not None and (not isinstance(status, str) or status not in CASE_STATUSES):
        raise ValueError("Unknown case status.")
    if type(limit) is not int or not 1 <= limit <= 25:
        raise ValueError("Limit must be between 1 and 25.")
    if type(offset) is not int or offset < 0:
        raise ValueError("Offset must be a non-negative integer.")
    query = "SELECT * FROM cutie_moderation_cases WHERE guild_id=?"
    params = [guild_id]
    if target_id is not None:
        query += " AND target_id=?"; params.append(target_id)
    if status is not None:
        query += " AND status=?"; params.append(status)
    query += " ORDER BY case_id DESC LIMIT ? OFFSET ?"; params.extend((limit, offset))
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(query, params)
        return [dict(row) for row in await cur.fetchall()]

async def resolve_case(guild_id: int, case_id: int, actor_id: int, note: str = "") -> bool:
    _validate_ids(guild_id, case_id, actor_id)
    if not isinstance(note, str) or len(note.strip()) > 500:
        raise ValueError("Resolution note must be text and at most 500 characters.")
    note = note.strip()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("UPDATE cutie_moderation_cases SET status='resolved',resolved_by=?,resolved_at=CURRENT_TIMESTAMP,resolution_note=? WHERE guild_id=? AND case_id=? AND status='open'",
            (actor_id,note,guild_id,case_id))
        changed = cur.rowcount == 1
        if changed:
            await db.execute("INSERT INTO cutie_moderation_case_audit(guild_id,case_id,actor_id,action,details) VALUES(?,?,?,?,?)",
                (guild_id,case_id,actor_id,"case_resolved",json.dumps({"note":note})))
        await db.commit()
    return changed


# Actual Discord enforcement is deliberately separated from case-only commands.
class ActionAppliedCaseLoggingError(RuntimeError):
    """Discord action succeeded, but its case record could not be persisted."""

ACTION_TYPES = {"warn", "timeout", "kick", "ban"}

def validate_action(action: str, reason: str, duration_seconds: int | None = None):
    if not isinstance(action, str) or action not in ACTION_TYPES:
        raise ValueError("Unsupported moderation action.")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        raise ValueError("Reason must contain 1–1,000 characters.")
    if action == "timeout":
        if type(duration_seconds) is not int or not 60 <= duration_seconds <= 2419200:
            raise ValueError("Timeout must be 60 seconds to 28 days.")
    elif duration_seconds is not None:
        raise ValueError("Duration is only valid for timeout.")
    return reason.strip()

async def execute_member_action(guild, target, moderator, action: str, reason: str,
                                duration_seconds: int | None = None):
    """Run a checked Discord action and return its case type.

    This checks server membership, bot permissions, role hierarchy, self/owner
    protections and duration. Warn only creates a record; timeout/kick/ban call
    Discord after the checks. Caller should permission-gate the moderator first.
    """
    reason = validate_action(action, reason, duration_seconds)
    if guild is None or getattr(target, "guild", None) is not guild:
        raise ValueError("Target must be a member of this server.")
    if getattr(moderator, "guild", None) is not guild:
        raise ValueError("Moderator must be a member of this server.")
    if target.id == moderator.id:
        raise ValueError("You cannot moderate yourself.")
    if target.id == guild.owner_id:
        raise ValueError("The server owner is protected from moderation actions.")
    me = guild.me
    if me is None:
        raise RuntimeError("CUTIE's bot member is unavailable.")
    if target.id == me.id:
        raise ValueError("CUTIE cannot moderate itself.")
    # Warn is a case-only record, not a Discord moderation API action, so
    # hierarchy checks should not prevent staff from documenting an incident.
    if action != "warn":
        if target.top_role >= moderator.top_role and moderator.id != guild.owner_id:
            raise PermissionError("Your highest role must be above the target's highest role.")
        if target.top_role >= me.top_role:
            raise PermissionError("CUTIE's highest role must be above the target's highest role.")
    if action == "warn":
        return await create_case(guild.id, target.id, moderator.id, "warn", reason)
    if action == "timeout":
        if not me.guild_permissions.moderate_members:
            raise PermissionError("CUTIE needs Moderate Members permission.")
        await target.timeout(__import__("datetime").timedelta(seconds=duration_seconds), reason=reason)
    elif action == "kick":
        if not me.guild_permissions.kick_members:
            raise PermissionError("CUTIE needs Kick Members permission.")
        await target.kick(reason=reason)
    elif action == "ban":
        if not me.guild_permissions.ban_members:
            raise PermissionError("CUTIE needs Ban Members permission.")
        await target.ban(reason=reason, delete_message_seconds=0)
    # Discord has already accepted the action. If persistence fails, raise a
    # dedicated error so the command never falsely says the action failed or
    # invites a blind retry that could cause duplicate moderation.
    try:
        return await create_case(guild.id, target.id, moderator.id, action, reason)
    except Exception as exc:
        log.exception("Discord action succeeded but moderation case persistence failed (guild=%s target=%s action=%s)", guild.id, target.id, action)
        raise ActionAppliedCaseLoggingError(
            f"{action} was applied to member {target.id}, but the moderation case could not be saved."
        ) from exc
