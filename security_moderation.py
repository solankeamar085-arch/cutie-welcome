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
    if case_type not in CASE_TYPES:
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

async def list_cases(guild_id: int, target_id: int | None = None, status: str | None = None, limit: int = 10):
    if type(guild_id) is not int or guild_id <= 0:
        raise ValueError("Invalid guild ID.")
    if target_id is not None and (type(target_id) is not int or target_id <= 0):
        raise ValueError("Invalid target ID.")
    if status is not None and status not in CASE_STATUSES:
        raise ValueError("Unknown case status.")
    if type(limit) is not int or not 1 <= limit <= 25:
        raise ValueError("Limit must be between 1 and 25.")
    query = "SELECT * FROM cutie_moderation_cases WHERE guild_id=?"
    params = [guild_id]
    if target_id is not None:
        query += " AND target_id=?"; params.append(target_id)
    if status is not None:
        query += " AND status=?"; params.append(status)
    query += " ORDER BY case_id DESC LIMIT ?"; params.append(limit)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(query, params)
        return [dict(row) for row in await cur.fetchall()]

async def resolve_case(guild_id: int, case_id: int, actor_id: int, note: str = "") -> bool:
    _validate_ids(guild_id, case_id, actor_id)
    if not isinstance(note, str) or len(note.strip()) > 500:
        raise ValueError("Resolution note must be at most 500 characters.")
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
