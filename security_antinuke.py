"""Persistent, validated AntiNuke rule configuration for CUTIE.

This module stores rule settings only; event detection and enforcement must call
the permission guard and use the configured actions in a separate handler.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import aiosqlite
import discord
from config import DB_PATH

log = logging.getLogger("cutie.security.antinuke")

RULES = {
    "channel_delete": "Mass channel deletion",
    "channel_create": "Mass channel creation",
    "role_delete": "Mass role deletion",
    "role_create": "Mass role creation",
    "member_ban": "Mass member bans",
    "member_kick": "Mass member kicks",
    "webhook_create": "Webhook creation",
    "bot_add": "Bot additions",
    "dangerous_role": "Dangerous role assignment",
    "server_update": "Server settings changes",
}
PUNISHMENTS = frozenset({
    "alert", "warn", "timeout", "kick", "tempban", "ban",
    "strip_roles", "quarantine",
})
WHITELIST_CATEGORIES = frozenset({
    "antinuke", "automod", "moderation", "antiraid", "antispam", "everyone_here",
    "link_filter",
})
DEFAULTS = {
    "enabled": False,
    "threshold": 3,
    "window_seconds": 10,
    "punishments": ["alert", "timeout"],
    "timeout_seconds": 600,
    "tempban_seconds": 3600,
    "alert_channel_id": None,
    "exempt_role_ids": [],
    "exempt_member_ids": [],
}


def validate_rule_config(rule_key: str, config: dict) -> dict:
    """Normalize a complete rule config and reject unsafe/invalid values."""
    if rule_key not in RULES:
        raise ValueError("Unknown AntiNuke rule.")
    if not isinstance(config, dict):
        raise ValueError("Rule configuration must be an object.")
    unknown_keys = set(config) - set(DEFAULTS)
    if unknown_keys:
        raise ValueError("Unknown AntiNuke config keys: " + ", ".join(sorted(unknown_keys)))
    merged = {**DEFAULTS, **config}
    if not isinstance(merged["enabled"], bool):
        raise ValueError("enabled must be true or false.")
    if type(merged["threshold"]) is not int or not 2 <= merged["threshold"] <= 100:
        raise ValueError("Threshold must be an integer between 2 and 100.")
    if type(merged["window_seconds"]) is not int or not 3 <= merged["window_seconds"] <= 3600:
        raise ValueError("Time window must be between 3 and 3600 seconds.")
    if type(merged["timeout_seconds"]) is not int or not 60 <= merged["timeout_seconds"] <= 2419200:
        raise ValueError("Timeout duration must be 60 seconds to 28 days.")
    if type(merged["tempban_seconds"]) is not int or not 60 <= merged["tempban_seconds"] <= 2592000:
        raise ValueError("Temporary ban duration must be 60 seconds to 30 days.")
    actions = merged["punishments"]
    if (not isinstance(actions, list) or not actions
            or any(not isinstance(action, str) or action not in PUNISHMENTS
                   for action in actions)):
        raise ValueError("Choose one or more supported punishment actions.")
    # Keep ordering while removing duplicates; always ensure alert is included.
    actions = list(dict.fromkeys(actions))
    if "alert" not in actions:
        actions.insert(0, "alert")
    for key in ("exempt_role_ids", "exempt_member_ids"):
        values = merged[key]
        if not isinstance(values, list) or any(type(v) is not int or v <= 0 for v in values):
            raise ValueError(f"{key} must contain positive integer Discord IDs.")
        merged[key] = sorted(set(values))
    channel_id = merged["alert_channel_id"]
    if channel_id is not None and (type(channel_id) is not int or channel_id <= 0):
        raise ValueError("Alert channel must be a positive Discord channel ID or None.")
    return {
        "enabled": merged["enabled"],
        "threshold": merged["threshold"],
        "window_seconds": merged["window_seconds"],
        "punishments": actions,
        "timeout_seconds": merged["timeout_seconds"],
        "tempban_seconds": merged["tempban_seconds"],
        "alert_channel_id": channel_id,
        "exempt_role_ids": merged["exempt_role_ids"],
        "exempt_member_ids": merged["exempt_member_ids"],
    }


async def init_antinuke_db():
    # Ensure the configured database parent exists when this module is initialized
    # directly (e.g. tests or a feature-specific startup path).
    Path(DB_PATH).expanduser().parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cutie_antinuke_rules (
                guild_id INTEGER NOT NULL,
                rule_key TEXT NOT NULL,
                config_json TEXT NOT NULL,
                updated_by INTEGER NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (guild_id, rule_key)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cutie_antinuke_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                rule_key TEXT NOT NULL,
                actor_id INTEGER NOT NULL,
                occurred_at REAL NOT NULL
            )
        """)
        await db.execute("""
            CREATE INDEX IF NOT EXISTS idx_cutie_antinuke_events_window
            ON cutie_antinuke_events(guild_id, rule_key, occurred_at)
        """)
        await db.commit()


async def get_rule_config(guild_id: int, rule_key: str) -> dict:
    if type(guild_id) is not int or guild_id <= 0 or rule_key not in RULES:
        raise ValueError("Invalid guild or AntiNuke rule.")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT config_json FROM cutie_antinuke_rules WHERE guild_id=? AND rule_key=?",
            (guild_id, rule_key))
        row = await cur.fetchone()
    if not row:
        return validate_rule_config(rule_key, DEFAULTS)
    try:
        raw = json.loads(row[0])
        return validate_rule_config(rule_key, raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        log.error("Invalid saved AntiNuke config for guild=%s rule=%s; returning disabled safe defaults",
                  guild_id, rule_key)
        safe = validate_rule_config(rule_key, DEFAULTS)
        safe["enabled"] = False
        return safe


async def save_rule_config(guild_id: int, rule_key: str, config: dict, actor_id: int):
    if any(type(value) is not int or value <= 0 for value in (guild_id, actor_id)):
        raise ValueError("Guild and actor IDs must be positive integers.")
    normalized = validate_rule_config(rule_key, config)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO cutie_antinuke_rules(guild_id,rule_key,config_json,updated_by,updated_at)
            VALUES(?,?,?,?,CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id,rule_key) DO UPDATE SET
                config_json=excluded.config_json,
                updated_by=excluded.updated_by,
                updated_at=CURRENT_TIMESTAMP
        """, (guild_id, rule_key, json.dumps(normalized, sort_keys=True), actor_id))
        await db.execute("""
            INSERT INTO cutie_security_audit(guild_id,actor_id,action,target_type,target_id,details)
            VALUES(?,?,?,?,?,?)
        """, (guild_id, actor_id, "antinuke_rule_saved", "rule", None,
              json.dumps({"rule_key": rule_key, "enabled": normalized["enabled"],
                          "threshold": normalized["threshold"],
                          "window_seconds": normalized["window_seconds"],
                          "punishments": normalized["punishments"]})))
        await db.commit()
    return normalized


async def record_event_and_check_threshold(guild_id: int, rule_key: str, actor_id: int,
                                           occurred_at: float) -> tuple[bool, int, dict]:
    """Record a detected audit event and return (triggered, count, config).

    Caller must already have validated the audit-log actor and exemptions.
    This helper never takes moderation action by itself.
    """
    config = await get_rule_config(guild_id, rule_key)
    if not config["enabled"]:
        return False, 0, config
    if any(type(value) is not int or value <= 0 for value in (guild_id, actor_id)):
        raise ValueError("Invalid event guild/actor ID.")
    if type(occurred_at) not in (int, float) or occurred_at <= 0:
        raise ValueError("Event timestamp must be a positive number.")
    cutoff = float(occurred_at) - config["window_seconds"]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM cutie_antinuke_events WHERE guild_id=? AND rule_key=? AND occurred_at<?",
            (guild_id, rule_key, cutoff))
        await db.execute(
            "INSERT INTO cutie_antinuke_events(guild_id,rule_key,actor_id,occurred_at) VALUES(?,?,?,?)",
            (guild_id, rule_key, actor_id, float(occurred_at)))
        cur = await db.execute(
            "SELECT COUNT(*) FROM cutie_antinuke_events WHERE guild_id=? AND rule_key=? AND actor_id=? AND occurred_at>=?",
            (guild_id, rule_key, actor_id, cutoff))
        count = (await cur.fetchone())[0]
        await db.commit()
    # Trigger only on the threshold crossing, not every later event in the same
    # burst. This prevents repeated timeout attempts/alerts for one incident.
    return count == config["threshold"], count, config

class AntiNukeConfigView(discord.ui.View):
    """Owner/staff-permission guarded configuration UI for individual rules."""
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # Revalidate authorization on every component interaction; access may be
        # revoked after the panel was opened, and ephemeral UI is not a security boundary.
        if interaction.guild_id != self.guild_id or interaction.guild is None:
            await interaction.response.send_message(
                "This AntiNuke panel belongs to another server 💗", ephemeral=True
            )
            return False
        if interaction.user.id != self.actor_id:
            await interaction.response.send_message(
                "Only the staff member who opened this AntiNuke panel can use it 💗",
                ephemeral=True,
            )
            return False
        from security_staff import staff_permission_allowed
        allowed = await staff_permission_allowed(
            self.guild_id, interaction.user.id, interaction.guild.owner_id,
            {role.id for role in getattr(interaction.user, "roles", [])},
            "antinuke.configure",
        )
        if not allowed:
            await interaction.response.send_message(
                "Your CUTIE staff access no longer allows AntiNuke configuration 💗",
                ephemeral=True,
            )
            return False
        return True

    def __init__(self, guild_id: int, actor_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.actor_id = actor_id
        self.rule_key = "channel_delete"
        self.config = validate_rule_config(self.rule_key, DEFAULTS)

    @discord.ui.select(
        placeholder="Select AntiNuke rule…",
        options=[discord.SelectOption(label=label, value=key) for key, label in RULES.items()],
        min_values=1, max_values=1, row=0)
    async def rule_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        rule_key = select.values[0]
        try:
            config = await get_rule_config(self.guild_id, rule_key)
        except Exception:
            log.exception("AntiNuke config load failed for guild=%s rule=%s", self.guild_id, rule_key)
            return await interaction.response.send_message(
                "AntiNuke settings couldn't be loaded. Check host/database logs; no settings were changed 💗",
                ephemeral=True,
            )
        self.rule_key, self.config = rule_key, config
        state = "ON" if self.config["enabled"] else "OFF"
        await interaction.response.send_message(
            f"Loaded **{RULES[self.rule_key]}** · **{state}** · threshold {self.config['threshold']} / {self.config['window_seconds']}s. Adjust controls, then Save 💗",
            ephemeral=True)

    @discord.ui.select(
        placeholder="Threshold (actions in selected window)…",
        options=[discord.SelectOption(label=str(n), value=str(n)) for n in range(2, 11)],
        min_values=1, max_values=1, row=1)
    async def threshold_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.config["threshold"] = int(select.values[0])
        await interaction.response.send_message(f"Threshold set to {self.config['threshold']} (unsaved) 💗", ephemeral=True)

    @discord.ui.select(
        placeholder="Time window…",
        options=[discord.SelectOption(label=f"{n} seconds", value=str(n)) for n in (5, 10, 15, 30, 60, 120)],
        min_values=1, max_values=1, row=2)
    async def window_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.config["window_seconds"] = int(select.values[0])
        await interaction.response.send_message(f"Time window set to {self.config['window_seconds']}s (unsaved) 💗", ephemeral=True)

    @discord.ui.select(
        placeholder="Select punishment actions (alert is always included)…",
        options=[discord.SelectOption(label=action.replace("_", " ").title(), value=action)
                 for action in sorted(PUNISHMENTS)],
        min_values=1, max_values=len(PUNISHMENTS), row=3)
    async def punishment_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.config["punishments"] = list(select.values)
        if "alert" not in self.config["punishments"]:
            self.config["punishments"].append("alert")
        await interaction.response.send_message(
            "Punishments selected: " + ", ".join(self.config["punishments"]) + " (unsaved) 💗",
            ephemeral=True)

    @discord.ui.button(label="Enable / Disable Rule", emoji="🔘", style=discord.ButtonStyle.secondary, row=4)
    async def toggle_rule(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.config["enabled"] = not self.config["enabled"]
        await interaction.response.send_message(
            f"Rule is now staged **{'ON' if self.config['enabled'] else 'OFF'}**. Press Save to persist 💗",
            ephemeral=True)

    @discord.ui.button(label="Save Rule", emoji="💾", style=discord.ButtonStyle.success, row=4)
    async def save_rule(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            saved = await save_rule_config(self.guild_id, self.rule_key, self.config, interaction.user.id)
        except ValueError as exc:
            return await interaction.response.send_message(f"Couldn't save rule: {exc} 💗", ephemeral=True)
        except Exception:
            log.exception("AntiNuke config save failed for guild=%s rule=%s", self.guild_id, self.rule_key)
            return await interaction.response.send_message(
                "AntiNuke save failed safely. No success was reported; check host/database logs 💗",
                ephemeral=True,
            )
        await interaction.response.send_message(
            f"🎀 Saved **{RULES[self.rule_key]}** · **{'ON' if saved['enabled'] else 'OFF'}** · "
            f"threshold **{saved['threshold']} / {saved['window_seconds']}s** · "
            f"actions: {', '.join(saved['punishments'])}.\\n"
            "Rule enforcement is handled by CUTIE's active AntiNuke event listeners while the bot is online. Only alert and timeout can run automatically; destructive actions stay manual-review only 💗",
            ephemeral=True)
