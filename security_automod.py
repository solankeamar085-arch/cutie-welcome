"""Persistent, validated CUTIE Automod rule settings (configuration only)."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import aiosqlite
from config import DB_PATH

log = logging.getLogger("cutie.security.automod")
RULES = {
    "spam": "Repeated messages", "mentions": "Excessive mentions",
    "everyone_here": "Unauthorized @everyone / @here",
    "links": "Link filter", "invite_links": "Discord invite links",
    "bad_words": "Configured word filter", "caps": "Excessive caps",
    "attachments": "Attachment filter",
}
DEFAULT = {"enabled": False, "threshold": 5, "window_seconds": 8,
          "punishments": ["alert", "delete_message"], "timeout_seconds": 300,
          "max_mentions": 5, "max_caps_percent": 75, "words": [],
          "allowed_domains": [], "alert_channel_id": None}
VALID_ACTIONS = {"alert", "delete_message", "timeout"}


def default_config(rule: str) -> dict:
    """Return safe defaults, with broadcast-mention protection deleting and timing out by default."""
    config = dict(DEFAULT)
    if rule == "everyone_here":
        config["punishments"] = ["alert", "delete_message", "timeout"]
    return config


def validate_config(rule: str, config: dict) -> dict:
    if rule not in RULES or not isinstance(config, dict):
        raise ValueError("Unknown Automod rule or invalid config object.")
    if set(config) - set(DEFAULT):
        raise ValueError("Unknown Automod configuration key.")
    v = {**DEFAULT, **config}
    if type(v["enabled"]) is not bool:
        raise ValueError("enabled must be true or false.")
    for key, low, high in (("threshold", 2, 100), ("window_seconds", 2, 3600),
                           ("timeout_seconds", 60, 2419200), ("max_mentions", 1, 50),
                           ("max_caps_percent", 1, 100)):
        if type(v[key]) is not int or not low <= v[key] <= high:
            raise ValueError(f"{key} must be an integer between {low} and {high}.")
    channel_id = v["alert_channel_id"]\n    if channel_id is not None and (type(channel_id) is not int or channel_id <= 0):\n        raise ValueError("alert_channel_id must be a positive channel ID or null.")\n    actions = v["punishments"]
    if not isinstance(actions, list) or not actions or any(a not in VALID_ACTIONS for a in actions):
        raise ValueError("Select one or more supported punishment actions.")
    v["punishments"] = list(dict.fromkeys(actions))
    for key in ("words", "allowed_domains"):
        values = v[key]
        if not isinstance(values, list) or len(values) > 200 or any(not isinstance(x, str) or not x.strip() or len(x) > 100 for x in values):
            raise ValueError(f"{key} must be a list of up to 200 short strings.")
        normalized = list(dict.fromkeys(x.strip().lower() for x in values))
        # Keep persisted values within the Discord modal input capacity so settings can always be reopened.
        if len(",".join(normalized)) > 1000:
            raise ValueError(f"{key} must fit within the 1,000-character settings field.")
        v[key] = normalized
    return v


async def init_automod_db():
    Path(DB_PATH).expanduser().parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS cutie_automod_rules (
            guild_id INTEGER NOT NULL, rule_key TEXT NOT NULL, config_json TEXT NOT NULL,
            updated_by INTEGER NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(guild_id,rule_key))""")
        await db.commit()


async def get_automod_config(guild_id: int, rule: str) -> dict:
    if type(guild_id) is not int or guild_id <= 0 or rule not in RULES:
        raise ValueError("Invalid guild or Automod rule.")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT config_json FROM cutie_automod_rules WHERE guild_id=? AND rule_key=?", (guild_id, rule))
        row = await cur.fetchone()
    if not row:
        return validate_config(rule, default_config(rule))
    try:
        return validate_config(rule, json.loads(row[0]))
    except (json.JSONDecodeError, TypeError, ValueError):
        log.error("Corrupt Automod config guild=%s rule=%s; safe defaults returned", guild_id, rule)
        safe = validate_config(rule, default_config(rule)); safe["enabled"] = False
        return safe


async def save_automod_config(guild_id: int, rule: str, config: dict, actor_id: int) -> dict:
    if any(type(v) is not int or v <= 0 for v in (guild_id, actor_id)):
        raise ValueError("Guild and actor IDs must be positive.")
    normalized = validate_config(rule, config)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""INSERT INTO cutie_automod_rules(guild_id,rule_key,config_json,updated_by)
            VALUES(?,?,?,?) ON CONFLICT(guild_id,rule_key) DO UPDATE SET
            config_json=excluded.config_json,updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP""",
            (guild_id, rule, json.dumps(normalized, sort_keys=True), actor_id))
        await db.execute("""INSERT INTO cutie_security_audit(guild_id,actor_id,action,target_type,target_id,details)
            VALUES(?,?,?,?,?,?)""", (guild_id, actor_id, "automod_rule_saved", "rule", None,
            json.dumps({"rule": rule, "enabled": normalized["enabled"], "punishments": normalized["punishments"]})))
        await db.commit()
    return normalized



async def get_all_automod_configs(guild_id: int) -> dict:
    """Read and validate every rule in one SQLite connection per message."""
    if type(guild_id) is not int or guild_id <= 0:
        raise ValueError("Invalid guild ID.")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT rule_key, config_json FROM cutie_automod_rules WHERE guild_id=?",
            (guild_id,),
        )
        rows = await cur.fetchall()
    stored = {}
    for rule_key, raw in rows:
        if rule_key not in RULES:
            log.warning("Ignoring unknown Automod rule key in DB guild=%s rule=%s", guild_id, rule_key)
            continue
        try:
            stored[rule_key] = validate_config(rule_key, json.loads(raw))
        except (json.JSONDecodeError, TypeError, ValueError):
            log.error("Corrupt Automod config guild=%s rule=%s; safe defaults returned", guild_id, rule_key)
            safe = validate_config(rule_key, DEFAULT)
            safe["enabled"] = False
            stored[rule_key] = safe
    return {rule: stored.get(rule, validate_config(rule, default_config(rule))) for rule in RULES}
