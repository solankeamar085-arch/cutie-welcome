"""Persistent, validated category-based CUTIE Security whitelist.

Whitelist entries are scoped to one guild and one security category. This module
stores exemptions only; each detector must explicitly consult is_whitelisted()
before counting or applying actions.
"""
from __future__ import annotations

import logging
from pathlib import Path

import aiosqlite
from config import DB_PATH
from security_antinuke import WHITELIST_CATEGORIES

log = logging.getLogger("cutie.security.whitelist")


def _validate_ids(guild_id: int, target_id: int, actor_id: int | None = None) -> None:
    values = (guild_id, target_id) if actor_id is None else (guild_id, target_id, actor_id)
    if any(type(value) is not int or value <= 0 for value in values):
        raise ValueError("Guild, target and actor IDs must be positive Discord IDs.")


def validate_category(category: str) -> str:
    if not isinstance(category, str) or category not in WHITELIST_CATEGORIES:
        raise ValueError("Unknown whitelist category.")
    return category


async def init_whitelist_db() -> None:
    Path(DB_PATH).expanduser().parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cutie_security_whitelist (
                guild_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                target_type TEXT NOT NULL CHECK(target_type IN ('member','role')),
                target_id INTEGER NOT NULL,
                added_by INTEGER NOT NULL,
                added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(guild_id, category, target_type, target_id)
            )
        """)
        await db.execute("""
            CREATE INDEX IF NOT EXISTS idx_cutie_whitelist_lookup
            ON cutie_security_whitelist(guild_id, category, target_type, target_id)
        """)
        await db.commit()


async def add_whitelist_entry(guild_id: int, category: str, target_type: str,
                              target_id: int, actor_id: int) -> bool:
    _validate_ids(guild_id, target_id, actor_id)
    category = validate_category(category)
    if target_type not in {"member", "role"}:
        raise ValueError("Whitelist target must be a member or role.")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
            INSERT OR IGNORE INTO cutie_security_whitelist
                (guild_id,category,target_type,target_id,added_by)
            VALUES(?,?,?,?,?)
        """, (guild_id, category, target_type, target_id, actor_id))
        inserted = cur.rowcount == 1
        await db.execute("""
            INSERT INTO cutie_security_audit(guild_id,actor_id,action,target_type,target_id,details)
            VALUES(?,?,?,?,?,?)
        """, (guild_id, actor_id, "whitelist_entry_added", target_type, target_id,
              __import__("json").dumps({"category": category, "duplicate": not inserted})))
        await db.commit()
    return inserted


async def remove_whitelist_entry(guild_id: int, category: str, target_type: str,
                                 target_id: int, actor_id: int) -> bool:
    _validate_ids(guild_id, target_id, actor_id)
    category = validate_category(category)
    if target_type not in {"member", "role"}:
        raise ValueError("Whitelist target must be a member or role.")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
            DELETE FROM cutie_security_whitelist
            WHERE guild_id=? AND category=? AND target_type=? AND target_id=?
        """, (guild_id, category, target_type, target_id))
        removed = cur.rowcount == 1
        await db.execute("""
            INSERT INTO cutie_security_audit(guild_id,actor_id,action,target_type,target_id,details)
            VALUES(?,?,?,?,?,?)
        """, (guild_id, actor_id, "whitelist_entry_removed", target_type, target_id,
              __import__("json").dumps({"category": category, "not_found": not removed})))
        await db.commit()
    return removed


async def list_whitelist_entries(guild_id: int, category: str) -> list[dict]:
    if type(guild_id) is not int or guild_id <= 0:
        raise ValueError("Guild ID must be a positive Discord ID.")
    category = validate_category(category)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("""
            SELECT target_type,target_id,added_by,added_at
            FROM cutie_security_whitelist
            WHERE guild_id=? AND category=?
            ORDER BY target_type,target_id
        """, (guild_id, category))
        return [dict(row) for row in await cur.fetchall()]


async def is_whitelisted(guild_id: int, category: str, member_id: int,
                         member_role_ids: set[int] | frozenset[int]) -> bool:
    """Return category-specific member/role exemption; invalid inputs fail closed."""
    if type(guild_id) is not int or guild_id <= 0 or type(member_id) is not int or member_id <= 0:
        return False
    try:
        category = validate_category(category)
    except ValueError:
        return False
    if not isinstance(member_role_ids, (set, frozenset)):
        return False
    if any(type(role_id) is not int or role_id <= 0 for role_id in member_role_ids):
        return False
    role_placeholders = ",".join("?" for _ in member_role_ids) or "NULL"
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute(
                "SELECT 1 FROM cutie_security_whitelist WHERE guild_id=? AND category=? AND "
                "((target_type='member' AND target_id=?) OR "
                "(target_type='role' AND target_id IN (" + role_placeholders + "))) LIMIT 1",
                (guild_id, category, member_id, *sorted(member_role_ids)))
            return await cur.fetchone() is not None
    except aiosqlite.Error:
        # A failed lookup is not a confirmed non-whitelisted member. Propagate
        # storage failure so enforcement callers skip the event instead of
        # acting on a member whose exemption state is unknown.
        log.exception("Whitelist lookup failed; exemption state is unknown")
        raise
