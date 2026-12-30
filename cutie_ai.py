"""CUTIE Gemini AI assistant: isolated settings, chat routing, control panel and safe audit tools."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections import defaultdict, deque
from typing import Any

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from config import DB_PATH, DATA_DIR

log = logging.getLogger("cutie.ai")

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


def normalize_gemini_model(value: str | None) -> str:
    """Return the model ID format expected by the Gemini API."""
    model = (value or "").strip()
    if model.startswith("models/"):
        model = model.removeprefix("models/")
    return model or DEFAULT_GEMINI_MODEL


GEMINI_MODEL = normalize_gemini_model(os.getenv("GEMINI_MODEL"))
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
ACCENT = discord.Color(0xF4B8D7)
DEFAULTS: dict[str, Any] = {
    "enabled": 0,
    "member_channel_id": None,
    "owner_channel_id": None,
    "public_chat_enabled": 1,
    "fun_enabled": 1,
    "owner_assistant_enabled": 1,
    "administrator_requested": 0,
    "selected_permissions": ["view_channel", "send_messages", "read_message_history", "embed_links"],
    "updated_by": None,
}
PERMISSION_OPTIONS = {
    "administrator": "Administrator",
    "manage_guild": "Manage Server",
    "manage_roles": "Manage Roles",
    "manage_channels": "Manage Channels",
    "view_audit_log": "View Audit Log",
    "view_channel": "View Channels",
    "send_messages": "Send Messages",
    "read_message_history": "Read Message History",
    "embed_links": "Embed Links",
    "attach_files": "Attach Files",
    "manage_messages": "Manage Messages",
    "manage_webhooks": "Manage Webhooks",
    "kick_members": "Kick Members",
    "ban_members": "Ban Members",
    "moderate_members": "Timeout Members",
    "connect": "Connect to Voice",
    "speak": "Speak in Voice",
}
PERMISSION_KEYS = tuple(PERMISSION_OPTIONS)
CHAT_HISTORY: dict[tuple[int, int], deque[tuple[str, str]]] = defaultdict(lambda: deque(maxlen=12))


async def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS cutie_ai_settings (
                guild_id INTEGER PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 0,
                member_channel_id INTEGER,
                owner_channel_id INTEGER,
                public_chat_enabled INTEGER NOT NULL DEFAULT 1,
                fun_enabled INTEGER NOT NULL DEFAULT 1,
                owner_assistant_enabled INTEGER NOT NULL DEFAULT 1,
                administrator_requested INTEGER NOT NULL DEFAULT 0,
                selected_permissions TEXT NOT NULL DEFAULT '["view_channel","send_messages","read_message_history","embed_links"]',
                updated_by INTEGER
            )
            """
        )
        await db.commit()


async def get_settings(guild_id: int) -> dict[str, Any]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM cutie_ai_settings WHERE guild_id = ?", (guild_id,))
        row = await cursor.fetchone()
    if not row:
        return dict(DEFAULTS)
    settings = dict(row)
    try:
        settings["selected_permissions"] = json.loads(settings.get("selected_permissions") or "[]")
    except (TypeError, json.JSONDecodeError):
        settings["selected_permissions"] = list(DEFAULTS["selected_permissions"])
    return {**DEFAULTS, **settings}


async def save_settings(guild_id: int, settings: dict[str, Any]) -> None:
    values = {**DEFAULTS, **settings}
    selected = [key for key in values["selected_permissions"] if key in PERMISSION_OPTIONS]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO cutie_ai_settings
            (guild_id, enabled, member_channel_id, owner_channel_id, public_chat_enabled,
             fun_enabled, owner_assistant_enabled, administrator_requested, selected_permissions, updated_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                enabled=excluded.enabled,
                member_channel_id=excluded.member_channel_id,
                owner_channel_id=excluded.owner_channel_id,
                public_chat_enabled=excluded.public_chat_enabled,
                fun_enabled=excluded.fun_enabled,
                owner_assistant_enabled=excluded.owner_assistant_enabled,
                administrator_requested=excluded.administrator_requested,
                selected_permissions=excluded.selected_permissions,
                updated_by=excluded.updated_by
            """,
            (
                guild_id, int(bool(values["enabled"])), values["member_channel_id"],
                values["owner_channel_id"], int(bool(values["public_chat_enabled"])),
                int(bool(values["fun_enabled"])), int(bool(values["owner_assistant_enabled"])),
                int(bool(values["administrator_requested"])), json.dumps(selected), values["updated_by"],
            ),
        )
        await db.commit()


def is_guild_owner(interaction: discord.Interaction) -> bool:
    return bool(interaction.guild and interaction.user.id == interaction.guild.owner_id)


def selected_permission_summary(settings: dict[str, Any]) -> str:
    selected = settings.get("selected_permissions", [])
    if settings.get("administrator_requested"):
        return "Administrator (requested) • Discord role permission must be granted separately"
    names = [PERMISSION_OPTIONS[key] for key in selected if key in PERMISSION_OPTIONS]
    return ", ".join(names) if names else "No individual permissions selected"


def build_panel_embed(guild: discord.Guild, settings: dict[str, Any]) -> discord.Embed:
    member_channel = guild.get_channel(settings.get("member_channel_id")) if settings.get("member_channel_id") else None
    owner_channel = guild.get_channel(settings.get("owner_channel_id")) if settings.get("owner_channel_id") else None
    embed = discord.Embed(
        title="୨୧ CUTIE AI • Gemini Control Center",
        description=(
            "Professional AI assistant • Member chat • Owner tools • Permission audit\n"
            "Changes save automatically. Sensitive Discord actions always require owner approval."
        ),
        color=ACCENT,
    )
    embed.add_field(name="AI Status", value="🟢 ON" if settings["enabled"] else "🔴 OFF", inline=True)
    embed.add_field(name="Member Chat", value="🟢 ON" if settings["public_chat_enabled"] else "🔴 OFF", inline=True)
    embed.add_field(name="Fun / Friendly Troll", value="🟢 ON" if settings["fun_enabled"] else "🔴 OFF", inline=True)
    embed.add_field(name="Owner Assistant", value="🟢 ON" if settings["owner_assistant_enabled"] else "🔴 OFF", inline=True)
    embed.add_field(name="Member Channel", value=member_channel.mention if member_channel else "Not selected", inline=True)
    embed.add_field(name="Owner Channel", value=owner_channel.mention if owner_channel else "Not selected", inline=True)
    embed.add_field(name="Bot Permission Profile", value=selected_permission_summary(settings), inline=False)
    embed.add_field(
        name="Permission note",
        value=(
            "This panel records the requested permission profile and checks actual bot permissions. "
            "It cannot grant permissions to CUTIE's own Discord role; an owner must update that role in Discord. "
            "Administrator is optional; individual permissions can be selected instead."
        ),
        inline=False,
    )
    embed.set_footer(text="♡ CUTIE AI • Gemini powered • Owner-only configuration")
    return embed


class AIChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, target: str, guild_id: int):
        super().__init__(
            channel_types=[discord.ChannelType.text],
            placeholder="Select the " + ("member chat" if target == "member" else "private owner") + " channel…",
            min_values=0,
            max_values=1,
            row=0 if target == "member" else 1,
        )
        self.target = target
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can configure CUTIE AI. 🔒", ephemeral=True)
        settings = await get_settings(self.guild_id)
        key = "member_channel_id" if self.target == "member" else "owner_channel_id"
        settings[key] = self.values[0].id if self.values else None
        settings["updated_by"] = interaction.user.id
        await save_settings(self.guild_id, settings)
        await interaction.response.edit_message(embed=build_panel_embed(interaction.guild, settings), view=AIControlPanel(self.guild_id))


class AIPermissionSelect(discord.ui.Select):
    def __init__(self, guild_id: int, selected: list[str]):
        options = [
            discord.SelectOption(label=label, value=key, default=key in selected)
            for key, label in PERMISSION_OPTIONS.items()
        ]
        super().__init__(
            placeholder="Choose individual permissions (Administrator is optional)…",
            min_values=0,
            max_values=len(options),
            options=options,
            row=2,
        )
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can configure CUTIE AI. 🔒", ephemeral=True)
        settings = await get_settings(self.guild_id)
        settings["selected_permissions"] = [value for value in self.values if value in PERMISSION_OPTIONS]
        settings["administrator_requested"] = 0
        settings["updated_by"] = interaction.user.id
        await save_settings(self.guild_id, settings)
        await interaction.response.edit_message(embed=build_panel_embed(interaction.guild, settings), view=AIControlPanel(self.guild_id))




ACTION_PERMISSION_OPTIONS = {
    "view_channel": "View Channel",
    "send_messages": "Send Messages",
    "read_message_history": "Read Message History",
    "embed_links": "Embed Links",
    "attach_files": "Attach Files",
    "manage_messages": "Manage Messages",
    "connect": "Connect",
    "speak": "Speak",
    "add_reactions": "Add Reactions",
    "manage_threads": "Manage Threads",
    "create_public_threads": "Create Public Threads",
    "send_messages_in_threads": "Send Messages in Threads",
    "use_external_emojis": "Use External Emojis",
    "mention_everyone": "Mention @everyone and @here",
    "use_application_commands": "Use Application Commands",
    "manage_nicknames": "Manage Nicknames",
    "change_nickname": "Change Nickname",
    "create_instant_invite": "Create Invite",
    "manage_events": "Manage Events",
    "send_tts_messages": "Send TTS Messages",
    "priority_speaker": "Priority Speaker",
    "stream": "Go Live",
    "use_voice_activation": "Use Voice Activity",
    "request_to_speak": "Request to Speak",
    "manage_emojis": "Manage Emojis and Stickers",
    "use_external_stickers": "Use External Stickers",
    "send_polls": "Send Polls",
    "create_events": "Create Events",
}


def parse_owner_action(raw: str) -> dict[str, Any] | None:
    """Parse only explicit, bounded admin actions; never let Gemini invent executable actions."""
    text = raw.strip()
    match = __import__("re").fullmatch(
        r"create role ([A-Za-z0-9 _.-]{2,90}) with permissions ([a-z_, ]{3,300})",
        text, flags=__import__("re").IGNORECASE,
    )
    if match:
        name = " ".join(match.group(1).split())
        requested = [key.strip().lower() for key in match.group(2).split(",") if key.strip()]
        safe_permissions = {
            "view_channel", "send_messages", "read_message_history",
            "use_application_commands", "embed_links", "attach_files",
        }
        if not requested or len(requested) != len(set(requested)) or any(key not in safe_permissions for key in requested):
            return None
        permission_values = {key: True for key in requested}
        permissions = discord.Permissions.none()
        for key, enabled in permission_values.items():
            setattr(permissions, key, enabled)
        if permissions.administrator or permissions.manage_guild or permissions.manage_roles or permissions.manage_channels:
            return None
        return {
            "kind": "create_role", "name": name, "permissions": permissions.value,
            "summary": f"Create **{discord.utils.escape_markdown(name)}** with only: {', '.join(requested)}. Administrator and management permissions are explicitly OFF.",
        }
    match = __import__("re").fullmatch(r"create role ([A-Za-z0-9 _.-]{2,90})", text, flags=__import__("re").IGNORECASE)
    if match:
        name = " ".join(match.group(1).split())
        return {"kind": "create_role", "name": name, "permissions": discord.Permissions.none().value, "summary": f"Create a role named **{discord.utils.escape_markdown(name)}** with no permissions."}
    match = __import__("re").fullmatch(r"delete role (?:<@&)?(\d{15,22})>?", text, flags=__import__("re").IGNORECASE)
    if match:
        return {"kind": "delete_role", "role_id": int(match.group(1)), "summary": f"Delete role ID **{match.group(1)}**. Role members will lose this role."}
    match = __import__("re").fullmatch(r"rename role (?:<@&)?(\d{15,22})>? to ([A-Za-z0-9 _.-]{2,90})", text, flags=__import__("re").IGNORECASE)
    if match:
        name = " ".join(match.group(2).strip().split())
        return {"kind": "rename_role", "role_id": int(match.group(1)), "name": name, "summary": f"Rename role ID **{match.group(1)}** to **{discord.utils.escape_markdown(name)}**."}
    match = __import__("re").fullmatch(r"create channel ([A-Za-z0-9 _.-]{2,90})", text, flags=__import__("re").IGNORECASE)
    if match:
        name = "-".join(match.group(1).strip().lower().split())
        return {"kind": "create_channel", "name": name, "summary": f"Create a text channel **#{discord.utils.escape_markdown(name)}** with default access."}
    match = __import__("re").fullmatch(r"create category ([A-Za-z0-9 _.-]{2,90})", text, flags=__import__("re").IGNORECASE)
    if match:
        name = " ".join(match.group(1).strip().split())
        return {"kind": "create_category", "name": name, "summary": f"Create category **{discord.utils.escape_markdown(name)}**."}
    match = __import__("re").fullmatch(r"delete category (?:<#)?(\d{15,22})>?", text, flags=__import__("re").IGNORECASE)
    if match:
        return {"kind": "delete_category", "category_id": int(match.group(1)), "summary": f"Delete category ID **{match.group(1)}**; its channels become uncategorized."}
    match = __import__("re").fullmatch(r"delete channel (?:<#)?(\d{15,22})>?", text, flags=__import__("re").IGNORECASE)
    if match:
        return {"kind": "delete_channel", "channel_id": int(match.group(1)), "summary": f"Delete channel ID **{match.group(1)}**. This cannot be undone by Discord."}
    match = __import__("re").fullmatch(r"rename channel (?:<#)?(\d{15,22})>? to ([A-Za-z0-9 _.-]{2,90})", text, flags=__import__("re").IGNORECASE)
    if match:
        name = "-".join(match.group(2).strip().lower().split())
        return {"kind": "rename_channel", "channel_id": int(match.group(1)), "name": name, "summary": f"Rename channel ID **{match.group(1)}** to **#{discord.utils.escape_markdown(name)}**."}
    match = __import__("re").fullmatch(r"move channel (?:<#)?(\d{15,22})>? to category (?:<#)?(\d{15,22})>?", text, flags=__import__("re").IGNORECASE)
    if match:
        return {"kind": "move_channel", "channel_id": int(match.group(1)), "category_id": int(match.group(2)), "summary": f"Move channel ID **{match.group(1)}** into category ID **{match.group(2)}**."}
    match = __import__("re").fullmatch(
        r"set channel role (?:<@&)?(\d{15,22})>? in channel (?:<#)?(\d{15,22})>? permissions allow ([a-z_, ]{1,1}.*?)(?: deny ([a-z_, ]{1,1}.*))?",
        text, flags=__import__("re").IGNORECASE,
    )
    if match:
        allow_keys = [key.strip().lower() for key in match.group(3).split(",") if key.strip()]
        deny_keys = [key.strip().lower() for key in (match.group(4) or "").split(",") if key.strip()]
        all_keys = allow_keys + deny_keys
        if (not allow_keys or len(all_keys) != len(set(all_keys))
                or any(key not in ACTION_PERMISSION_OPTIONS for key in all_keys)):
            return None
        return {
            "kind": "set_channel_permission_profile", "role_id": int(match.group(1)),
            "channel_id": int(match.group(2)), "allow_permissions": allow_keys,
            "deny_permissions": deny_keys,
            "summary": f"Apply exact channel overwrite profile to role ID **{match.group(1)}** in channel ID **{match.group(2)}**: ALLOW [{', '.join(allow_keys)}], DENY [{', '.join(deny_keys) or 'none'}], RESET all other channel permission flags to inherited.",
        }
    match = __import__("re").fullmatch(
        r"set permission (?:<#)?(\d{15,22})>? (?:<@&)?(\d{15,22})>? ([a-z_]+) (allow|deny|reset)",
        text, flags=__import__("re").IGNORECASE,
    )
    if match and match.group(3).lower() in ACTION_PERMISSION_OPTIONS:
        return {
            "kind": "set_channel_permission", "channel_id": int(match.group(1)),
            "role_id": int(match.group(2)), "permission": match.group(3).lower(),
            "allow": True if match.group(4).lower() == "allow" else False if match.group(4).lower() == "deny" else None,
            "summary": f"Set **{ACTION_PERMISSION_OPTIONS[match.group(3).lower()]}** for role ID **{match.group(2)}** in channel ID **{match.group(1)}** to **{match.group(4).upper()}**.",
        }
    match = __import__("re").fullmatch(
        r"set role permission (?:<@&)?(\d{15,22})>? ([a-z_]+) (allow|deny)",        text, flags=__import__("re").IGNORECASE,
    )
    if match and match.group(2).lower() in PERMISSION_OPTIONS:
        state = match.group(3).lower()
        return {
            "kind": "set_role_permission", "role_id": int(match.group(1)),
            "permission": match.group(2).lower(),
            "allow": state == "allow",
            "summary": f"Set **{PERMISSION_OPTIONS[match.group(2).lower()]}** for role ID **{match.group(1)}** to **{state.upper()}**. This changes server-wide role permissions; Discord roles have no neutral/inherited reset state.",
        }
    return None


class OwnerActionModal(discord.ui.Modal, title="CUTIE AI • Owner Action Request"):
    action_text = discord.ui.TextInput(
        label="Action syntax (exact supported commands)",
        placeholder="create role Community Helper",
        style=discord.TextStyle.short,
        min_length=5,
        max_length=180,
        required=True,
    )

    def __init__(self, guild_id: int):
        super().__init__(timeout=180)
        self.guild_id = guild_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can request an action. 🔒", ephemeral=True)
        action = parse_owner_action(str(self.action_text.value))
        if not action:
            return await interaction.response.send_message(
                "Unsupported action. Use: create role NAME • delete role ROLE_ID • create channel NAME • delete channel CHANNEL_ID • rename channel CHANNEL_ID to NEW_NAME • move channel CHANNEL_ID to category CATEGORY_ID • set permission CHANNEL_ID ROLE_ID permission allow/deny/reset • set role permission ROLE_ID permission allow/deny (role permissions have no reset state). Use Discord channel/role mentions or IDs.",
                ephemeral=True,
            )
        embed = discord.Embed(
            title="୨୧ CUTIE AI • Approval Required",
            description="**Proposed action**\n" + action["summary"] + "\n\nNothing has changed yet. Press Approve to execute this exact action.",
            color=discord.Color(0xF5B942),
        )
        embed.set_footer(text="Owner confirmation • One action • Permission and hierarchy checks run again")
        await interaction.response.send_message(embed=embed, view=OwnerActionApprovalView(self.guild_id, action), ephemeral=True)


class OwnerActionApprovalView(discord.ui.View):
    def __init__(self, guild_id: int, action: dict[str, Any]):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        self.action = action

    @discord.ui.button(label="Approve & Execute", emoji="✅", style=discord.ButtonStyle.success)
    async def approve(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can approve this action. 🔒", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        me = guild.me
        action = self.action
        try:
            if action["kind"] == "create_role":
                if not me.guild_permissions.manage_roles:
                    raise PermissionError("CUTIE needs Manage Roles.")
                permissions = discord.Permissions(int(action.get("permissions", 0)))
                # Defense in depth: never create a role with administrative or server-management flags.
                if permissions.administrator or permissions.manage_guild or permissions.manage_roles or permissions.manage_channels:
                    raise PermissionError("The requested role profile contains prohibited elevated permissions.")
                role = await guild.create_role(
                    name=action["name"], permissions=permissions, colour=discord.Color(0xA9C7F7),
                    reason=f"CUTIE AI action approved by owner {interaction.user.id}",
                )
                actual = role.permissions
                if actual.value != permissions.value:
                    raise RuntimeError("Discord read-back did not match the approved permission profile.")
                result = f"Created role {role.mention}. Permission read-back verified; Administrator and management permissions are OFF."
            elif action["kind"] == "delete_role":
                role = guild.get_role(action["role_id"])
                if not role:
                    raise ValueError("That role was not found.")
                if role.is_default() or role.managed or role >= me.top_role:
                    raise PermissionError("Discord role hierarchy or managed-role protection prevents this deletion.")
                if not me.guild_permissions.manage_roles:
                    raise PermissionError("CUTIE needs Manage Roles.")
                await role.delete(reason=f"CUTIE AI action approved by owner {interaction.user.id}")
                result = f"Deleted role **{discord.utils.escape_markdown(role.name)}**."
            elif action["kind"] == "rename_role":
                role = guild.get_role(action["role_id"])
                if not role:
                    raise ValueError("That role was not found.")
                if role.is_default() or role.managed or role >= me.top_role:
                    raise PermissionError("Discord role hierarchy or managed-role protection prevents this edit.")
                if not me.guild_permissions.manage_roles:
                    raise PermissionError("CUTIE needs Manage Roles.")
                old_name = role.name
                await role.edit(name=action["name"], reason=f"CUTIE AI role rename approved by owner {interaction.user.id}")
                result = f"Renamed role **{discord.utils.escape_markdown(old_name)}** to **{discord.utils.escape_markdown(role.name)}**."
            elif action["kind"] == "create_channel":
                if not me.guild_permissions.manage_channels:
                    raise PermissionError("CUTIE needs Manage Channels.")
                channel = await guild.create_text_channel(action["name"], reason=f"CUTIE AI action approved by owner {interaction.user.id}")
                result = f"Created channel {channel.mention}."
            elif action["kind"] == "create_category":
                if not me.guild_permissions.manage_channels:
                    raise PermissionError("CUTIE needs Manage Channels.")
                category = await guild.create_category(action["name"], reason=f"CUTIE AI action approved by owner {interaction.user.id}")
                result = f"Created category **{discord.utils.escape_markdown(category.name)}**."
            elif action["kind"] == "delete_category":
                category = guild.get_channel(action["category_id"])
                if not isinstance(category, discord.CategoryChannel):
                    raise ValueError("That category was not found.")
                if not me.guild_permissions.manage_channels:
                    raise PermissionError("CUTIE needs Manage Channels.")
                child_count = len(category.channels)
                await category.delete(reason=f"CUTIE AI category delete approved by owner {interaction.user.id}")
                result = f"Deleted category **{discord.utils.escape_markdown(category.name)}**. {child_count} child channel(s) are now uncategorized."
            elif action["kind"] == "delete_channel":
                channel = guild.get_channel(action["channel_id"])
                if not channel:
                    raise ValueError("That channel was not found.")
                if not me.guild_permissions.manage_channels:
                    raise PermissionError("CUTIE needs Manage Channels.")
                await channel.delete(reason=f"CUTIE AI action approved by owner {interaction.user.id}")
                result = f"Deleted channel **{discord.utils.escape_markdown(channel.name)}**."
            elif action["kind"] == "rename_channel":
                channel = guild.get_channel(action["channel_id"])
                if not channel or not isinstance(channel, discord.abc.GuildChannel):
                    raise ValueError("That channel was not found.")
                if not me.guild_permissions.manage_channels:
                    raise PermissionError("CUTIE needs Manage Channels.")
                old_name = channel.name
                await channel.edit(name=action["name"], reason=f"CUTIE AI rename approved by owner {interaction.user.id}")
                result = f"Renamed **{discord.utils.escape_markdown(old_name)}** to **{discord.utils.escape_markdown(channel.name)}**."
            elif action["kind"] == "move_channel":
                channel = guild.get_channel(action["channel_id"])
                category = guild.get_channel(action["category_id"])
                if not channel or not isinstance(channel, discord.abc.GuildChannel):
                    raise ValueError("That channel was not found.")
                if not isinstance(category, discord.CategoryChannel):
                    raise ValueError("The destination category was not found or is not a category.")
                if not me.guild_permissions.manage_channels:
                    raise PermissionError("CUTIE needs Manage Channels.")
                await channel.edit(category=category, reason=f"CUTIE AI move approved by owner {interaction.user.id}")
                result = f"Moved **{discord.utils.escape_markdown(channel.name)}** into **{discord.utils.escape_markdown(category.name)}**."
            elif action["kind"] == "set_role_permission":
                role = guild.get_role(action["role_id"])
                if not role:
                    raise ValueError("That role was not found.")
                if role.is_default() or role.managed or role >= me.top_role:
                    raise PermissionError("Discord role hierarchy or managed-role protection prevents this edit.")
                if not me.guild_permissions.manage_roles:
                    raise PermissionError("CUTIE needs Manage Roles to edit server-wide role permissions.")
                updated_permissions = discord.Permissions(role.permissions.value)
                setattr(updated_permissions, action["permission"], bool(action["allow"]))
                await role.edit(permissions=updated_permissions, reason=f"CUTIE AI role permission change approved by owner {interaction.user.id}")
                result = f"Updated server-wide **{PERMISSION_OPTIONS[action['permission']]}** for role **{discord.utils.escape_markdown(role.name)}**."
            elif action["kind"] == "set_channel_permission_profile":
                channel = guild.get_channel(action["channel_id"])
                role = guild.get_role(action["role_id"])
                if not channel or not isinstance(channel, discord.abc.GuildChannel):
                    raise ValueError("That channel was not found.")
                if not role:
                    raise ValueError("That role was not found.")
                if role.is_default() or role.managed or role >= me.top_role:
                    raise PermissionError("CUTIE cannot edit this role because it is protected or at/above the bot's top role.")
                if not me.guild_permissions.manage_channels:
                    raise PermissionError("CUTIE needs Manage Channels to edit channel overwrites.")
                overwrite = discord.PermissionOverwrite()
                for key in discord.Permissions.VALID_FLAGS:
                    setattr(overwrite, key, None)
                for key in action["allow_permissions"]:
                    setattr(overwrite, key, True)
                for key in action["deny_permissions"]:
                    setattr(overwrite, key, False)
                await channel.set_permissions(
                    role, overwrite=overwrite,
                    reason=f"CUTIE AI exact channel permission profile approved by owner {interaction.user.id}",
                )
                actual = channel.overwrites_for(role)
                expected = overwrite
                mismatches = [key for key in discord.Permissions.VALID_FLAGS if getattr(actual, key, None) != getattr(expected, key, None)]
                if mismatches:
                    raise RuntimeError("Channel overwrite read-back mismatch: " + ", ".join(mismatches[:10]))
                result = (
                    f"Applied and verified exact channel permissions for **{discord.utils.escape_markdown(role.name)}** "
                    f"in **{discord.utils.escape_markdown(channel.name)}**. Allowed: "
                    f"{', '.join(action['allow_permissions'])}; denied: "
                    f"{', '.join(action['deny_permissions']) or 'none'}; every unspecified flag reset to inherited."
                )
            elif action["kind"] == "set_channel_permission":
                channel = guild.get_channel(action["channel_id"])
                role = guild.get_role(action["role_id"])
                if not channel or not isinstance(channel, discord.abc.GuildChannel):
                    raise ValueError("That channel was not found.")
                if not role:
                    raise ValueError("That role was not found.")
                if role.is_default() or role.managed or role >= me.top_role:
                    raise PermissionError("CUTIE cannot edit this role because it is protected, managed, or at/above the bot's top role.")
                if not me.guild_permissions.manage_channels:
                    raise PermissionError("CUTIE needs Manage Channels to edit channel overwrites.")
                await channel.set_permissions(
                    role,
                    **{action["permission"]: action["allow"]},
                    reason=f"CUTIE AI permission change approved by owner {interaction.user.id}",
                )
                result = f"Updated **{ACTION_PERMISSION_OPTIONS[action['permission']]}** for **{discord.utils.escape_markdown(role.name)}** in **{discord.utils.escape_markdown(channel.name)}**."
            else:
                raise ValueError("Unknown action type.")
            # Confirm the resulting Discord state before reporting success.
            if action["kind"] == "create_role" and guild.get_role(role.id) is None:
                raise RuntimeError("Discord accepted the request, but the created role could not be verified in the guild cache.")
            if action["kind"] == "rename_role" and role.name != action["name"]:
                raise RuntimeError("Discord did not return the requested role name after editing.")
            if action["kind"] == "delete_role" and guild.get_role(action["role_id"]) is not None:
                raise RuntimeError("Discord accepted the request, but the deleted role is still present in the guild cache.")
            if action["kind"] == "delete_channel" and guild.get_channel(action["channel_id"]) is not None:
                raise RuntimeError("Discord accepted the request, but the deleted channel is still present in the guild cache.")
            if action["kind"] == "create_channel" and guild.get_channel(channel.id) is None:
                raise RuntimeError("Discord accepted the request, but the created channel could not be verified in the guild cache.")
            if action["kind"] == "create_category" and guild.get_channel(category.id) is None:
                raise RuntimeError("Discord accepted the request, but the created category could not be verified in the guild cache.")
            if action["kind"] == "delete_category" and guild.get_channel(action["category_id"]) is not None:
                raise RuntimeError("Discord accepted the request, but the deleted category is still present in the guild cache.")
            if action["kind"] == "rename_channel" and channel.name != action["name"]:
                raise RuntimeError("Discord did not return the requested channel name after editing.")
            if action["kind"] == "move_channel" and channel.category_id != category.id:
                raise RuntimeError("Discord did not return the requested destination category after moving the channel.")
            if action["kind"] == "set_role_permission":
                actual_value = getattr(role.permissions, action["permission"])
                if action["allow"] is not None and actual_value != action["allow"]:
                    raise RuntimeError("Discord permission read-back did not match the approved role permission change.")
            if action["kind"] == "set_channel_permission":
                actual_value = getattr(channel.overwrites_for(role), action["permission"])
                if actual_value != action["allow"]:
                    raise RuntimeError("Discord permission read-back did not match the approved channel overwrite (including reset to inherited).")
            for item in self.children:
                item.disabled = True
            await interaction.edit_original_response(view=self)
            await interaction.followup.send("୨୧ **CUTIE AI • Action completed & verified** ✨\n" + result, ephemeral=True)
        except (discord.HTTPException, ValueError, PermissionError, RuntimeError) as exc:
            await interaction.followup.send(f"୨୧ **CUTIE AI • Action not completed**\n{discord.utils.escape_markdown(str(exc))}", ephemeral=True)

    @discord.ui.button(label="Reject", emoji="✖️", style=discord.ButtonStyle.danger)
    async def reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can reject this action. 🔒", ephemeral=True)
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content="Action rejected. No Discord changes were made. 💗", embed=None, view=self)


class BulkChannelDeleteApprovalView(discord.ui.View):
    """Owner-confirmed bulk delete using a frozen channel-ID preview."""
    def __init__(self, guild_id: int, channel_ids: list[int]):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        self.channel_ids = list(channel_ids[:15])

    @discord.ui.button(label="Approve • Delete Listed Channels", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def approve_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can approve this action. 🔒", ephemeral=True)
        guild = interaction.guild
        me = guild.me
        if not me or not me.guild_permissions.manage_channels:
            return await interaction.response.send_message("CUTIE needs Manage Channels to delete channels.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        deleted, failed, missing = [], [], []
        for channel_id in self.channel_ids:
            channel = guild.get_channel(channel_id)
            if not isinstance(channel, discord.TextChannel):
                missing.append(str(channel_id))
                continue
            try:
                name = channel.name
                await channel.delete(reason=f"CUTIE AI bulk channel deletion approved by owner {interaction.user.id}")
                deleted.append(name)
            except discord.HTTPException as exc:
                failed.append(f"{channel.name} ({exc.status})")
        for item in self.children:
            item.disabled = True
        try:
            await interaction.edit_original_response(view=self)
        except discord.HTTPException:
            pass
        lines = [
            "୨୧ **CUTIE AI • Bulk Delete Result**",
            f"Deleted: **{len(deleted)} / {len(self.channel_ids)}**",
        ]
        if deleted:
            lines.append("Deleted channels: " + ", ".join(discord.utils.escape_markdown(name) for name in deleted[:15]))
        if failed:
            lines.append("Failed: " + ", ".join(discord.utils.escape_markdown(item) for item in failed[:10]))
        if missing:
            lines.append("No longer present / not text channels: " + ", ".join(missing[:10]))
        await interaction.followup.send("\n".join(lines)[:1900], ephemeral=True)

    @discord.ui.button(label="Cancel • Keep Channels", emoji="✖️", style=discord.ButtonStyle.secondary)
    async def cancel_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can cancel this request. 🔒", ephemeral=True)
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content="Cancelled. No channels were deleted. 💗", embed=None, view=self)


def parse_owner_chat_action(text: str, guild: discord.Guild) -> dict[str, Any] | None:
    """Resolve a small set of explicit natural-language owner requests to the existing approval workflow."""
    value = text.strip()
    # Accept normal owner chat phrasing such as "Cutie, please create a role named Test".
    # The owner-only channel and guild-owner checks remain enforced by the caller.
    value = __import__("re").sub(r"^(?:<@!?\d+>|cutie)\s*[,!:.-]?\s*", "", value, flags=__import__("re").IGNORECASE)
    value = __import__("re").sub(r"^please\s+", "", value, flags=__import__("re").IGNORECASE)
    match = __import__("re").fullmatch(
        r"create (?:a )?role named (.{2,90}) with permissions ([a-z_, ]{3,300})",
        value, flags=__import__("re").IGNORECASE,
    )
    if match:
        return parse_owner_action("create role " + match.group(1).strip() + " with permissions " + match.group(2).strip())
    match = __import__("re").fullmatch(r"create (?:a )?role named (.{2,90})", value, flags=__import__("re").IGNORECASE)
    if match:
        return parse_owner_action("create role " + match.group(1).strip())
    match = __import__("re").fullmatch(r"delete (?:the )?role #?([A-Za-z0-9 _.-]{2,90})", value, flags=__import__("re").IGNORECASE)
    if match:
        roles = [role for role in guild.roles if role.name.casefold() == match.group(1).strip().casefold()]
        if len(roles) == 1:
            return parse_owner_action(f"delete role {roles[0].id}")
    match = __import__("re").fullmatch(r"rename (?:the )?role #?([A-Za-z0-9 _.-]{2,90}) to ([A-Za-z0-9 _.-]{2,90})", value, flags=__import__("re").IGNORECASE)
    if match:
        roles = [role for role in guild.roles if role.name.casefold() == match.group(1).strip().casefold()]
        if len(roles) == 1:
            return parse_owner_action(f"rename role {roles[0].id} to {match.group(2).strip()}")
    match = __import__("re").fullmatch(r"create (?:a )?(?:text )?channel named (.{2,90})", value, flags=__import__("re").IGNORECASE)
    if match:
        return parse_owner_action("create channel " + match.group(1).strip())
    match = __import__("re").fullmatch(r"create (?:a )?category named (.{2,90})", value, flags=__import__("re").IGNORECASE)
    if match:
        return parse_owner_action("create category " + match.group(1).strip())
    match = __import__("re").fullmatch(r"delete category #?([A-Za-z0-9 _.-]{2,90})", value, flags=__import__("re").IGNORECASE)
    if match:
        matches = [category for category in guild.categories if category.name.casefold() == match.group(1).strip().casefold()]
        if len(matches) == 1:
            return parse_owner_action(f"delete category {matches[0].id}")
    match = __import__("re").fullmatch(r"rename channel #?([A-Za-z0-9_-]{2,90}) to #?([A-Za-z0-9 _.-]{2,90})", value, flags=__import__("re").IGNORECASE)
    if match:
        old_name = match.group(1).casefold()
        channels = [channel for channel in guild.text_channels if channel.name.casefold() == old_name]
        if len(channels) == 1:
            return parse_owner_action(f"rename channel {channels[0].id} to {match.group(2).strip()}")
    match = __import__("re").fullmatch(r"move channel #?([A-Za-z0-9_-]{2,90}) to category #?([A-Za-z0-9 _.-]{2,90})", value, flags=__import__("re").IGNORECASE)
    if match:
        channel_matches = [channel for channel in guild.text_channels if channel.name.casefold() == match.group(1).casefold()]
        category_matches = [channel for channel in guild.categories if channel.name.casefold() == match.group(2).casefold()]
        if len(channel_matches) == 1 and len(category_matches) == 1:
            return parse_owner_action(f"move channel {channel_matches[0].id} to category {category_matches[0].id}")
    match = __import__("re").fullmatch(r"move channel #?([A-Za-z0-9_-]{2,90}) to the same category as #?([A-Za-z0-9_-]{2,90})", value, flags=__import__("re").IGNORECASE)
    if match:
        moving = [channel for channel in guild.text_channels if channel.name.casefold() == match.group(1).casefold()]
        reference = [channel for channel in guild.text_channels if channel.name.casefold() == match.group(2).casefold()]
        if len(moving) == 1 and len(reference) == 1 and reference[0].category:
            return parse_owner_action(f"move channel {moving[0].id} to category {reference[0].category.id}")
    match = __import__("re").fullmatch(r"delete (?:the )?channel #?([A-Za-z0-9 _.-]{2,90})", value, flags=__import__("re").IGNORECASE)
    if match:
        channels = [channel for channel in guild.channels if channel.name.casefold() == match.group(1).strip().casefold()]
        if len(channels) == 1:
            return parse_owner_action(f"delete channel {channels[0].id}")
    match = __import__("re").fullmatch(r"set role #?([A-Za-z0-9 _.-]{2,90}) permission ([a-z_]+) (allow|deny)", value, flags=__import__("re").IGNORECASE)
    if match:
        roles = [role for role in guild.roles if role.name.casefold() == match.group(1).strip().casefold()]
        if len(roles) == 1:
            return parse_owner_action(f"set role permission {roles[0].id} {match.group(2).lower()} {match.group(3).lower()}")
    match = __import__("re").fullmatch(
        r"set channel permissions for role #?([A-Za-z0-9 _.-]{2,90}) in #?([A-Za-z0-9 _.-]{2,90}) allow ([a-z_, ]{1,1}.*?) (?:deny ([a-z_, ]{1,1}.*))?",
        value, flags=__import__("re").IGNORECASE,
    )
    if match:
        roles = [role for role in guild.roles if role.name.casefold() == match.group(1).strip().casefold()]
        channels = [channel for channel in guild.channels if channel.name.casefold() == match.group(2).strip().casefold()]
        if len(roles) == 1 and len(channels) == 1:
            return parse_owner_action(
                f"set channel role {roles[0].id} in channel {channels[0].id} permissions allow {match.group(3).strip()}"
                + (f" deny {match.group(4).strip()}" if match.group(4) else "")
            )
    match = __import__("re").fullmatch(r"set (?:channel )?permission for role #?([A-Za-z0-9 _.-]{2,90}) in channel #?([A-Za-z0-9 _.-]{2,90}) ([a-z_]+) (allow|deny|reset)", value, flags=__import__("re").IGNORECASE)
    if match:
        roles = [role for role in guild.roles if role.name.casefold() == match.group(1).strip().casefold()]
        channels = [channel for channel in guild.channels if channel.name.casefold() == match.group(2).strip().casefold()]
        if len(roles) == 1 and len(channels) == 1:
            return parse_owner_action(f"set permission {channels[0].id} {roles[0].id} {match.group(3).lower()} {match.group(4).lower()}")
    return None


def is_channel_list_request(text: str) -> bool:
    value = text.casefold()
    return "channel" in value and any(word in value for word in ("list", "fetch", "show", "scan", "names and ids", "pull"))


def is_bulk_channel_delete_request(text: str) -> bool:
    value = text.casefold()
    return "delete" in value and "channel" in value and any(word in value for word in ("first 15", "15 channel", "15 text channel", "fifteen"))


async def handle_owner_discord_tools(message: discord.Message) -> bool:
    """Run small, explicit Discord read/action tools from the private owner AI chat."""
    guild = message.guild
    if not guild or message.author.id != guild.owner_id:
        return False
    text = message.content.strip()
    bot_member = guild.me
    action = parse_owner_chat_action(text, guild)
    if action:
        embed = discord.Embed(
            title="୨୧ CUTIE AI • Owner Approval Required",
            description="**Live Discord action proposal**\n" + action["summary"] + "\n\nNo changes have been made. Approve to execute this exact action.",
            color=discord.Color(0xF5B942),
        )
        embed.set_footer(text="Owner-only • Rechecks bot permissions and hierarchy • Verifies result")
        await message.channel.send(embed=embed, view=OwnerActionApprovalView(guild.id, action))
        return True
    if is_channel_list_request(text):
        if not bot_member or not bot_member.guild_permissions.view_channel:
            await message.channel.send("CUTIE doesn't currently have permission to view channels.", allowed_mentions=discord.AllowedMentions.none())
            return True
        channels = guild.text_channels[:15]
        if not channels:
            await message.channel.send("Live Discord result: no text channels were returned for this server.", allowed_mentions=discord.AllowedMentions.none())
            return True
        rows = []
        for index, channel in enumerate(channels, 1):
            visible = channel.permissions_for(bot_member).view_channel
            rows.append(f"{index}. **#{discord.utils.escape_markdown(channel.name)}** • ID \`{channel.id}\` • {'visible' if visible else 'hidden to bot'}")
        header = f"୨୧ **Live Discord Tool • First {len(channels)} Text Channels**\nServer: **{discord.utils.escape_markdown(guild.name)}**\nFetched from this connected guild object (no Gemini-generated list):\n"
        await message.channel.send(header + "\n".join(rows), allowed_mentions=discord.AllowedMentions.none())
        return True
    if is_bulk_channel_delete_request(text):
        if not bot_member or not bot_member.guild_permissions.manage_channels:
            await message.channel.send("CUTIE needs Manage Channels to carry out a deletion after approval.", allowed_mentions=discord.AllowedMentions.none())
            return True
        channels = guild.text_channels[:15]
        if not channels:
            await message.channel.send("Live Discord result: there are no text channels to preview; nothing will be deleted.", allowed_mentions=discord.AllowedMentions.none())
            return True
        rows = [f"{index}. **#{discord.utils.escape_markdown(channel.name)}** • ID \`{channel.id}\`" for index, channel in enumerate(channels, 1)]
        embed = discord.Embed(
            title="୨୧ CUTIE AI • Bulk Delete Approval",
            description=(
                f"**Server:** {discord.utils.escape_markdown(guild.name)}\n"
                f"**Exact target snapshot:** first {len(channels)} text channels by current Discord position\n\n"
                + "\n".join(rows)
                + "\n\n⚠️ This is destructive and cannot be undone. Nothing has been deleted. Approve only if this exact list is correct."
            ),
            color=discord.Color(0xE76F8A),
        )
        embed.set_footer(text="Owner-only confirmation • IDs frozen in preview • Max 15 text channels")
        await message.channel.send(embed=embed, view=BulkChannelDeleteApprovalView(guild.id, [channel.id for channel in channels]))
        return True


class AIControlPanel(discord.ui.View):
    def __init__(self, guild_id: int, settings: dict[str, Any] | None = None):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.settings = settings or dict(DEFAULTS)
        self.add_item(AIChannelSelect("member", guild_id))
        self.add_item(AIChannelSelect("owner", guild_id))
        self.add_item(AIPermissionSelect(guild_id, self.settings.get("selected_permissions", [])))

    async def _toggle(self, interaction: discord.Interaction, key: str, label: str) -> None:
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can configure CUTIE AI. 🔒", ephemeral=True)
        settings = await get_settings(self.guild_id)
        settings[key] = 0 if settings.get(key) else 1
        settings["updated_by"] = interaction.user.id
        await save_settings(self.guild_id, settings)
        await interaction.response.edit_message(embed=build_panel_embed(interaction.guild, settings), view=AIControlPanel(self.guild_id, settings))

    @discord.ui.button(label="AI ON / OFF", emoji="🤖", style=discord.ButtonStyle.primary, row=3)
    async def ai_toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle(interaction, "enabled", "AI")

    @discord.ui.button(label="Member Chat ON / OFF", emoji="💬", style=discord.ButtonStyle.secondary, row=3)
    async def chat_toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle(interaction, "public_chat_enabled", "Member chat")

    @discord.ui.button(label="Fun / Troll ON / OFF", emoji="🎀", style=discord.ButtonStyle.secondary, row=3)
    async def fun_toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle(interaction, "fun_enabled", "Fun")

    @discord.ui.button(label="Owner AI ON / OFF", emoji="🔐", style=discord.ButtonStyle.secondary, row=4)
    async def owner_toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle(interaction, "owner_assistant_enabled", "Owner assistant")

    @discord.ui.button(label="Administrator Permission", emoji="🛡️", style=discord.ButtonStyle.secondary, row=4)
    async def admin_toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can configure CUTIE AI. 🔒", ephemeral=True)
        settings = await get_settings(self.guild_id)
        settings["administrator_requested"] = 0 if settings.get("administrator_requested") else 1
        if settings["administrator_requested"]:
            settings["selected_permissions"] = []
        else:
            settings["selected_permissions"] = list(DEFAULTS["selected_permissions"])
        settings["updated_by"] = interaction.user.id
        await save_settings(self.guild_id, settings)
        await interaction.response.edit_message(embed=build_panel_embed(interaction.guild, settings), view=AIControlPanel(self.guild_id, settings))

    @discord.ui.button(label="Owner Action • Approval", emoji="🧰", style=discord.ButtonStyle.primary, row=3)
    async def action_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can request actions. 🔒", ephemeral=True)
        await interaction.response.send_modal(OwnerActionModal(self.guild_id))

    @discord.ui.button(label="Permission Scan", emoji="🔎", style=discord.ButtonStyle.success, row=4)
    async def scan_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_guild_owner(interaction) or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("Only this server's owner can run the AI permission scan. 🔒", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        report = await build_permission_report(interaction.guild, interaction.guild.me)
        await interaction.followup.send(report, ephemeral=True)


async def build_permission_report(guild: discord.Guild, bot_member: discord.Member | None) -> str:
    if bot_member is None:
        return "CUTIE AI Permission Scan • Could not resolve CUTIE's server member object."
    actual = bot_member.guild_permissions
    wanted = set(discord.Permissions.VALID_FLAGS)
    permission_label = lambda key: PERMISSION_OPTIONS.get(key, key.replace("_", " ").title())
    granted = [permission_label(key) for key in wanted if getattr(actual, key, False)]
    missing = [permission_label(key) for key in wanted if not getattr(actual, key, False)]
    admin_roles = [role.name for role in guild.roles if role.permissions.administrator]
    high_risk = {
        "administrator": "Administrator", "manage_guild": "Manage Server",
        "manage_roles": "Manage Roles", "manage_channels": "Manage Channels",
        "ban_members": "Ban Members", "kick_members": "Kick Members",
        "manage_webhooks": "Manage Webhooks", "manage_messages": "Manage Messages",
        "moderate_members": "Timeout Members",
    }
    risky_role_rows = []
    detailed_role_rows = []
    for role in guild.roles:
        flags = [label for key, label in high_risk.items() if getattr(role.permissions, key, False)]
        if flags:
            risky_role_rows.append(f"{discord.utils.escape_markdown(role.name)}: {', '.join(flags)}")
        enabled_flags = [PERMISSION_OPTIONS.get(key, key.replace("_", " ").title()) for key in discord.Permissions.VALID_FLAGS if getattr(role.permissions, key, False)]
        if enabled_flags:
            detailed_role_rows.append(f"{discord.utils.escape_markdown(role.name)}: {', '.join(enabled_flags[:12])}")
    lines = [
        "୨୧ **CUTIE AI • Permission Audit**",
        f"Server: **{discord.utils.escape_markdown(guild.name)}**",
        f"Bot role: **{discord.utils.escape_markdown(bot_member.top_role.name)}**",
        f"Actual Administrator: **{'Yes' if actual.administrator else 'No'}**",
        f"All Discord permission flags effective for CUTIE: **{len(granted)}/{len(wanted)}**",
        "Missing: " + (", ".join(missing[:12]) if missing else "None"),
        "Roles with Administrator: " + (", ".join(discord.utils.escape_markdown(name) for name in admin_roles[:15]) or "None"),
        "Roles with elevated permissions: " + ("; ".join(risky_role_rows[:6]) or "None"),
        "Role permission details: " + ("; ".join(detailed_role_rows[:6]) or "No selected permissions granted"),
        "",
        "**Channel visibility snapshot**",
    ]
    visible = []
    hidden = []
    guild_channels = [channel for channel in guild.channels if isinstance(channel, discord.abc.GuildChannel)]
    auditable_channels = [channel for channel in guild_channels if not isinstance(channel, discord.CategoryChannel)]
    auditable_channels.extend(thread for thread in guild.threads if thread not in auditable_channels)
    for channel in auditable_channels:
        if channel.permissions_for(bot_member).view_channel:
            visible.append(channel.name)
        else:
            hidden.append(channel.name)
    lines.append(f"Channels/active cached threads scanned for visibility (category containers excluded): **{len(auditable_channels)}**")
    lines.append(f"Visible to CUTIE: **{len(visible)}** • Hidden: **{len(hidden)}**")
    lines.append("Channel overwrite detail (sample):")
    overwrite_rows = []
    overwrite_count = 0
    for channel in guild_channels:
        for target, overwrite in channel.overwrites.items():
            explicit = [key for key in discord.Permissions.VALID_FLAGS if getattr(overwrite, key, None) is not None]
            if explicit:
                overwrite_count += 1
                allow = [PERMISSION_OPTIONS.get(key, key.replace("_", " ").title()) for key in explicit if getattr(overwrite, key) is True]
                deny = [PERMISSION_OPTIONS.get(key, key.replace("_", " ").title()) for key in explicit if getattr(overwrite, key) is False]
                target_name = getattr(target, "name", str(target.id))
                target_kind = "member" if isinstance(target, discord.Member) else "role"
                overwrite_rows.append(f"#{discord.utils.escape_markdown(channel.name)} / {target_kind} {discord.utils.escape_markdown(target_name)}: allow[{', '.join(allow[:4])}] deny[{', '.join(deny[:4])}]")
    lines.append(f"Explicit role/member overwrites scanned across channels and category containers: **{overwrite_count}**")
    lines.extend(overwrite_rows[:8] or ["No explicit role/channel overwrites found."])
    if len(overwrite_rows) > 8:
        lines.append(f"Additional overwrite detail rows: **{len(overwrite_rows) - 8}** (scan counted all; report lists first 8).")
    if hidden:
        lines.append("Hidden from bot: " + ", ".join(discord.utils.escape_markdown(name) for name in hidden[:12]))
    lines.extend([
        "",
        "This is a read-only audit. It does not change permissions or roles.",
        "Any future fix must show a proposed diff and receive server-owner approval before execution.",
    ])
    return "\n".join(lines)[:1900]


def _system_prompt(owner_mode: bool, fun_enabled: bool) -> str:
    base = (
        "You are CUTIE, the server's own cute, smart and professional assistant. Speak in a warm, natural, feminine conversational style with gentle confidence and a friendly personality; do not sound robotic or like a canned chatbot. You are still an AI assistant, never claim to be a real human, and only explain that when directly relevant or asked. "
        "Never mention Google, Gemini, any model/provider, API, or backend unless the user explicitly asks "
        "what technology powers you. Do not introduce yourself or repeat a greeting unless the user asks; "
        "respond directly and naturally to the message. Be helpful, concise, warm and clever. "
        "You are an AI assistant, not a real human. Use the user's language and mirror Hindi/Hinglish/English naturally. "
        "Avoid repetitive canned lines, overly flirty intimacy, harassment, hate, or humiliating personal attacks. "
    )
    if fun_enabled and not owner_mode:
        base += "In the member channel, allow light playful trolling, witty banter and friendly roasts when the vibe fits; keep it kind and opt out if someone seems upset. "
    else:
        base += "Keep a focused, professional tone. "
    if owner_mode:
        base += (
            "You are speaking privately with the server owner. Help naturally with Discord administration, channel creation and organization, role and channel permission management, "
            "audit interpretation, Python/discord.py coding, debugging, architecture and GitHub workflows. "
            "You may explain or prepare an action plan, but do not claim to have scanned, changed, created, deleted, "
            "or fixed Discord resources unless a verified tool result confirms it. Never execute or recommend automatic "
            "sensitive changes without a clear owner approval step. Ask for the relevant code/error when needed."
        )
    return base


async def _gemini_reply(prompt: str, history: deque[tuple[str, str]], owner_mode: bool, fun_enabled: bool) -> str:
    if not GEMINI_API_KEY:
        return "Gemini AI is not configured yet. Server owner: add GEMINI_API_KEY in the host's private Environment Variables, then restart CUTIE. 🔑"
    try:
        from google import genai
    except ImportError:
        return "Gemini SDK is missing. Please install the new requirements and restart CUTIE."

    client = genai.Client(api_key=GEMINI_API_KEY)
    context = "\n".join(f"{role}: {content}" for role, content in history)
    full_prompt = _system_prompt(owner_mode, fun_enabled) + "\n\nRecent conversation:\n" + context + "\n\nUser message: " + prompt
    try:
        response = await asyncio.to_thread(client.models.generate_content, model=GEMINI_MODEL, contents=full_prompt)
        text = (getattr(response, "text", None) or "").strip()
        return text[:7000] if text else "Gemini ne is baar blank reply diya—ek baar phir try karo. 💗"
    except Exception:
        log.exception("Gemini response failed")
        return "Gemini se abhi reply nahi aa paaya. API key, quota aur hosting connection check karo. 💗"


async def handle_message(message: discord.Message) -> None:
    if message.author.bot or not message.guild or not message.content.strip():
        return
    settings = await get_settings(message.guild.id)
    if not settings["enabled"]:
        return
    member_channel = settings.get("member_channel_id")
    owner_channel = settings.get("owner_channel_id")
    owner_mode = message.channel.id == owner_channel
    member_mode = message.channel.id == member_channel and settings["public_chat_enabled"]
    if not owner_mode and not member_mode:
        return
    if owner_mode:
        if not settings["owner_assistant_enabled"] or message.author.id != message.guild.owner_id:
            return
    if message.content.startswith(("!", "C.", "/")):
        return
    if owner_mode and await handle_owner_discord_tools(message):
        return
    key = (message.guild.id, message.channel.id)
    history = CHAT_HISTORY[key]
    async with message.channel.typing():
        reply = await _gemini_reply(message.content, history, owner_mode, bool(settings["fun_enabled"]))
    history.append(("User", message.content[:1500]))
    history.append(("CUTIE", reply[:1500]))
    allowed = discord.AllowedMentions.none()
    for start in range(0, len(reply), 1900):
        await message.channel.send(reply[start:start + 1900], allowed_mentions=allowed)


def register_commands(bot: commands.Bot) -> None:
    group = app_commands.Group(name="cutie", description="CUTIE AI and assistant controls")

    @group.command(name="ai", description="Open the private Gemini AI control panel")
    @app_commands.guild_only()
    async def ai_panel(interaction: discord.Interaction):
        if not is_guild_owner(interaction):
            return await interaction.response.send_message("Only this server's owner can open the CUTIE AI control panel. 🔒", ephemeral=True)
        await init_db()
        settings = await get_settings(interaction.guild_id)
        await interaction.response.send_message(
            embed=build_panel_embed(interaction.guild, settings),
            view=AIControlPanel(interaction.guild_id, settings),
            ephemeral=True,
        )

    bot.tree.add_command(group)
