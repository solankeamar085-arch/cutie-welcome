import asyncio
import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from config import DB_PATH

log = logging.getLogger("cutie.roles")
ACCENT = 0xECA9D2
ROLE_DB = Path(DB_PATH)
ROLE_EMOJIS = ["🌷", "🌸", "🎀", "💗", "✨", "🦋", "🌈", "🍓", "🍒", "🌻", "🐰", "💜", "🩵", "🩷", "⭐", "🍀", "🐬", "☁️", "🧸", "🪻", "🌙", "🫧", "🍑", "💎", "🪽"]


def connect():
    ROLE_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(ROLE_DB)
    db.row_factory = sqlite3.Row
    return db


@contextmanager
def db_session():
    db = connect()
    try:
        with db:
            yield db
    finally:
        db.close()


async def init_role_db():
    with db_session() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS role_panels (
            panel_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
            panel_type TEXT NOT NULL, channel_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
            title TEXT NOT NULL, description TEXT NOT NULL, created_by INTEGER NOT NULL,
            exclusive_roles INTEGER NOT NULL DEFAULT 1)""")
        # Safe migration for existing CUTIE databases created before this setting.
        columns = {row["name"] for row in db.execute("PRAGMA table_info(role_panels)").fetchall()}
        if "exclusive_roles" not in columns:
            db.execute("ALTER TABLE role_panels ADD COLUMN exclusive_roles INTEGER NOT NULL DEFAULT 1")
        db.execute("""CREATE TABLE IF NOT EXISTS role_panel_items (
            item_id INTEGER PRIMARY KEY AUTOINCREMENT, panel_id INTEGER NOT NULL,
            role_id INTEGER NOT NULL, emoji TEXT NOT NULL DEFAULT '🎀', label TEXT NOT NULL,
            UNIQUE(panel_id, role_id))""")
        db.execute("""CREATE TABLE IF NOT EXISTS reaction_role_map (
            guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
            emoji TEXT NOT NULL, role_id INTEGER NOT NULL,
            PRIMARY KEY(channel_id, message_id, emoji))""")
        db.execute("""CREATE TABLE IF NOT EXISTS role_react_manager_roles (
            guild_id INTEGER PRIMARY KEY, role_id INTEGER NOT NULL, configured_by INTEGER NOT NULL)""")


def role_embed(title="🎀 CUTIE • Role React Studio", description=None):
    e = discord.Embed(title=title, description=description or
        "A sweet little space to create and manage server roles 🌸\nChoose a studio below and customize your role panels 💗",
        color=discord.Color(ACCENT))
    e.set_footer(text="Private admin controls • CUTIE ♡")
    return e


def role_success_embed(title, description):
    embed = role_embed(f"✨ {title} • Success!", f"🌸  →  💫  →  🎀\n\n{description}\n\n╰┈➤ **Saved with love by CUTIE** 💗")
    embed.color = discord.Color(0xBFE8D0)
    embed.set_footer(text="CUTIE • Sweet little updates 🌷")
    return embed


async def animate_role_success(i, title, description, view=None):
    loading = role_embed("⏳ Just a little moment…", "🌸  →  💫  →  🎀\n\nCUTIE is saving your changes, please wait a second 💗")
    await i.response.send_message(embed=loading, ephemeral=True)
    message = await i.original_response()
    await asyncio.sleep(0.35)
    await message.edit(embed=role_success_embed(title, description), view=view)


def admin_check(i):
    return i.guild_id is not None and i.user.guild_permissions.manage_guild


def has_role_react_access(i):
    if i.guild_id is None:
        return False
    if i.user.guild_permissions.manage_guild:
        return True
    with db_session() as db:
        row = db.execute("SELECT role_id FROM role_react_manager_roles WHERE guild_id=?", (i.guild_id,)).fetchone()
    return bool(row and any(role.id == row["role_id"] for role in getattr(i.user, "roles", [])))


class RoleReactHome(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not has_role_react_access(i):
            await i.response.send_message("Role React Manager role or Manage Server permission is needed for CUTIE Role Studio 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Button Studio", emoji="🔘", style=discord.ButtonStyle.primary, row=0)
    async def button_studio(self, i, b):
        await i.response.edit_message(embed=role_embed("🎀 CUTIE • Button Studio",
            "Create role panels with clickable buttons, then publish them in a server channel 🌷"),
            view=StudioPanel(self.guild_id, "button"))

    @discord.ui.button(label="React Studio", emoji="🌸", style=discord.ButtonStyle.secondary, row=0)
    async def react_studio(self, i, b):
        await i.response.edit_message(embed=role_embed("🌸 CUTIE • React Studio",
            "Create emoji reaction role panels. Members react to receive a role and remove their reaction to give it back 💗"),
            view=StudioPanel(self.guild_id, "reaction"))

    @discord.ui.button(label="Role Panel Manager", emoji="🗂️", style=discord.ButtonStyle.secondary, row=1)
    async def manager(self, i, b):
        with db_session() as db:
            rows = db.execute("SELECT panel_id,panel_type,title,channel_id,message_id FROM role_panels WHERE guild_id=? ORDER BY panel_id DESC LIMIT 25", (self.guild_id,)).fetchall()
        if not rows:
            return await i.response.send_message("No role panels yet 🌷 Create one in Button Studio or React Studio first.", ephemeral=True)
        options = [discord.SelectOption(label=f"#{r['panel_id']} • {r['title'][:80]}", value=str(r["panel_id"]), description=f"{r['panel_type'].title()} panel in channel {r['channel_id']}") for r in rows]
        await i.response.send_message(embed=role_embed("🗂️ CUTIE • Role Panel Manager", "Select an existing panel below to view its details or remove it 💗"),
            view=PanelManagerView(self.guild_id, options), ephemeral=True)

    @discord.ui.button(label="Role Permission Studio", emoji="🔐", style=discord.ButtonStyle.primary, row=2)
    async def permission_studio(self, i, b):
        with db_session() as db:
            row = db.execute("SELECT role_id FROM role_react_manager_roles WHERE guild_id=?", (self.guild_id,)).fetchone()
        current = i.guild.get_role(row["role_id"]) if row and i.guild else None
        description = f"**Current Manager Role:** {current.mention if current else 'Not configured'}\n\nChoose a server role below to grant access to CUTIE Role Setup. Only Manage Server admins can change this permission.\nChanges save automatically 💗"
        await i.response.send_message(embed=role_embed("🔐 CUTIE • Role Permission Studio", description),
            view=RolePermissionStudio(self.guild_id), ephemeral=True)

    @discord.ui.button(label="Home", emoji="🏠", style=discord.ButtonStyle.secondary, row=4)
    async def home(self, i, b):
        await i.response.edit_message(embed=role_embed(), view=self)


class RolePermissionStudio(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.add_item(RolePermissionSelect())

    async def admin_only(self, i):
        if i.guild_id != self.guild_id or not admin_check(i):
            await i.response.send_message("Only a server admin with Manage Server permission can change the manager role 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Remove Manager Role", emoji="🗑️", style=discord.ButtonStyle.danger, row=1)
    async def clear_role(self, i, b):
        if not await self.admin_only(i):
            return
        with db_session() as db:
            db.execute("DELETE FROM role_react_manager_roles WHERE guild_id=?", (self.guild_id,))
        await animate_role_success(i, "Manager Role Removed", "The manager role was cleared successfully.\nManage Server admins still have access 💗", view=RolePermissionStudio(self.guild_id))

    @discord.ui.button(label="Back to Role Setup", emoji="🏠", style=discord.ButtonStyle.secondary, row=2)
    async def back_home(self, i, b):
        if i.guild_id != self.guild_id or not has_role_react_access(i):
            return await i.response.send_message("Role React Manager role or Manage Server permission is needed 💗", ephemeral=True)
        await i.response.edit_message(embed=role_embed(), view=RoleReactHome(self.guild_id))


class RolePermissionSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(placeholder="🔎 Search Role React Manager role", min_values=1, max_values=1, row=0)

    async def callback(self, i):
        if i.guild_id is None or not admin_check(i):
            return await i.response.send_message("Only a server admin with Manage Server permission can set the manager role 💗", ephemeral=True)
        role = self.values[0]
        if role.is_default() or role.managed:
            return await i.response.send_message("Please select a normal server role, not @everyone or an integration-managed role 🌷", ephemeral=True)
        with db_session() as db:
            db.execute("INSERT INTO role_react_manager_roles(guild_id,role_id,configured_by) VALUES(?,?,?) ON CONFLICT(guild_id) DO UPDATE SET role_id=excluded.role_id, configured_by=excluded.configured_by",
                (i.guild_id, role.id, i.user.id))
        await animate_role_success(i, "Manager Role Set", f"{role.mention} can open /role-setup and manage Button + Reaction panels.\nOnly one manager role is active per server.\nChanges saved successfully 💗", view=RolePermissionStudio(i.guild_id))


class PanelManagerView(discord.ui.View):
    def __init__(self, guild_id, options):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.add_item(PanelManagerSelect(options))
    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not has_role_react_access(i):
            await i.response.send_message("Role React Manager role or Manage Server permission is needed 💗", ephemeral=True)
            return False
        return True


class PanelManagerSelect(discord.ui.Select):
    def __init__(self, options):
        super().__init__(placeholder="🗂️ Choose a role panel to manage", min_values=1, max_values=1, options=options)
    async def callback(self, i):
        panel_id = int(self.values[0])
        with db_session() as db:
            row = db.execute("SELECT * FROM role_panels WHERE panel_id=? AND guild_id=?", (panel_id, i.guild_id)).fetchone()
            items = db.execute("SELECT role_id,emoji,label FROM role_panel_items WHERE panel_id=?", (panel_id,)).fetchall()
        if row is None:
            return await i.response.send_message("That panel was not found. Refresh the manager and try again 🌷", ephemeral=True)
        desc = f"**Type:** {row['panel_type'].title()}\n**Channel:** <#{row['channel_id']}>\n**Message ID:** `{row['message_id']}`\n**Roles:** " + (", ".join(f"{x['emoji']} <@&{x['role_id']}>" for x in items) or "None")
        desc += f"\n**Exclusive roles:** {'ON — one role per panel' if row['exclusive_roles'] else 'OFF — multiple roles allowed'}"
        await i.response.send_message(embed=role_embed(f"🗂️ Panel #{panel_id}", desc),
            view=DeletePanelView(panel_id, i.guild_id, row["channel_id"], row["message_id"], bool(row["exclusive_roles"])), ephemeral=True)


class DeletePanelView(discord.ui.View):
    def __init__(self, panel_id, guild_id, channel_id, message_id, exclusive_roles=True):
        super().__init__(timeout=180)
        self.panel_id, self.guild_id, self.channel_id, self.message_id = panel_id, guild_id, channel_id, message_id
        self.exclusive_roles = bool(exclusive_roles)

    @discord.ui.button(label="Toggle Exclusive Roles", emoji="🔀", style=discord.ButtonStyle.primary, row=0)
    async def toggle_exclusive(self, i, b):
        if i.guild_id != self.guild_id or not has_role_react_access(i):
            return await i.response.send_message("Role React Manager role or Manage Server permission is needed 💗", ephemeral=True)
        self.exclusive_roles = not self.exclusive_roles
        with db_session() as db:
            db.execute("UPDATE role_panels SET exclusive_roles=? WHERE panel_id=? AND guild_id=?",
                (int(self.exclusive_roles), self.panel_id, self.guild_id))
        state = "ON — members can hold only one role from this panel" if self.exclusive_roles else "OFF — members can hold multiple roles from this panel"
        await animate_role_success(i, "Exclusive Roles Updated", f"Panel #{self.panel_id}\n**Exclusive roles:** {state}\nSetting saved automatically 💗", view=self)
    @discord.ui.button(label="Delete Panel", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def delete(self, i, b):
        if i.guild_id != self.guild_id or not has_role_react_access(i):
            return await i.response.send_message("Manage Server permission is needed 💗", ephemeral=True)
        channel = i.guild.get_channel(self.channel_id)
        try:
            msg = await channel.fetch_message(self.message_id) if isinstance(channel, discord.TextChannel) else None
            if msg:
                await msg.delete()
            elif channel is None:
                log.warning("Role panel channel %s is missing; removing saved panel record %s", self.channel_id, self.panel_id)
        except discord.NotFound:
            pass
        except discord.Forbidden:
            return await i.response.send_message("I couldn't delete the public panel. Check my Manage Messages permission 💗", ephemeral=True)
        with db_session() as db:
            db.execute("DELETE FROM reaction_role_map WHERE guild_id=? AND channel_id=? AND message_id=?", (self.guild_id, self.channel_id, self.message_id))
            db.execute("DELETE FROM role_panel_items WHERE panel_id=?", (self.panel_id,))
            db.execute("DELETE FROM role_panels WHERE panel_id=? AND guild_id=?", (self.panel_id, self.guild_id))
        await animate_role_success(i, "Role Panel Removed", "The selected public panel and its saved role mappings have been deleted 💗", view=None)


class StudioPanel(discord.ui.View):
    def __init__(self, guild_id, panel_type):
        super().__init__(timeout=600)
        self.guild_id = guild_id
        self.panel_type = panel_type

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not has_role_react_access(i):
            await i.response.send_message("Manage Server permission is needed for these controls 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Create Panel", emoji="✨", style=discord.ButtonStyle.success, row=0)
    async def create(self, i, b):
        await i.response.send_modal(RolePanelModal(self.guild_id, self.panel_type, i.user.id))

    @discord.ui.button(label="Home", emoji="🏠", style=discord.ButtonStyle.secondary, row=4)
    async def home(self, i, b):
        await i.response.edit_message(embed=role_embed(), view=RoleReactHome(self.guild_id))

    @discord.ui.button(label="Refresh", emoji="🔄", style=discord.ButtonStyle.secondary, row=4)
    async def refresh(self, i, b):
        title = "🎀 CUTIE • Button Studio" if self.panel_type == "button" else "🌸 CUTIE • React Studio"
        await i.response.edit_message(embed=role_embed(title, "Panel refreshed. Choose Create Panel to make a new role panel 💗"), view=self)


class RolePanelModal(discord.ui.Modal):
    def __init__(self, guild_id, panel_type, user_id):
        super().__init__(title="🎀 Create Button Role Panel" if panel_type == "button" else "🌸 Create Reaction Role Panel")
        self.guild_id, self.panel_type, self.user_id = guild_id, panel_type, user_id
        self.panel_title = discord.ui.TextInput(label="Panel title", max_length=100, default="Choose your roles 🎀")
        self.description = discord.ui.TextInput(label="Panel description", style=discord.TextStyle.paragraph,
            max_length=900, required=False, default="Tap a button or react below to pick your roles 💗")
        self.add_item(self.panel_title)
        self.add_item(self.description)

    async def on_submit(self, i):
        if i.guild_id != self.guild_id or i.user.id != self.user_id or not has_role_react_access(i):
            return await i.response.send_message("This setup belongs to its creator and server. Role React Manager role or Manage Server permission is required 💗", ephemeral=True)
        await i.response.send_message(
            embed=role_embed("🌷 Panel Draft • Step 2",
                f"**{discord.utils.escape_markdown(self.panel_title.value)}**\n{discord.utils.escape_markdown(self.description.value)}\n\n1. Select up to 20 roles in React Studio or 25 in Button Studio below.\n2. Choose the channel to publish in.\n3. Press **Publish Panel** when ready.\n\nThis draft is private until published 💗"),
            view=RolePanelBuilder(self.guild_id, self.panel_type, self.user_id, self.panel_title.value, self.description.value),
            ephemeral=True)


class RolePanelBuilder(discord.ui.View):
    def __init__(self, guild_id, panel_type, user_id, title, description):
        super().__init__(timeout=300)
        self.guild_id, self.panel_type, self.user_id = guild_id, panel_type, user_id
        self.title, self.description = title, description
        self.roles = []
        self.channel = None
        self.add_item(RoleMultiSelect(panel_type))
        self.add_item(PublishChannelSelect())

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or i.user.id != self.user_id or not has_role_react_access(i):
            await i.response.send_message("This private draft belongs to its creator and server. Role React Manager role or Manage Server permission is required 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Publish Panel", emoji="📣", style=discord.ButtonStyle.success, row=2)
    async def publish(self, i, b):
        if not self.roles:
            return await i.response.send_message("Please select at least one role first 🌷", ephemeral=True)
        if self.channel is None:
            return await i.response.send_message("Please choose a publish channel first 📍", ephemeral=True)
        guild = i.guild
        if guild is None or self.channel is None:
            return await i.response.send_message("Please choose a valid publish channel first 🌷", ephemeral=True)
        # Discord ChannelSelect may return a PartialChannel, not a TextChannel.
        # Resolve it through the guild before validating permissions or publishing.
        channel = guild.get_channel(self.channel.id)
        if channel is None:
            try:
                channel = await guild.fetch_channel(self.channel.id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return await i.response.send_message("I couldn't access that channel. Please select a text channel where CUTIE has permission 💗", ephemeral=True)
        if not isinstance(channel, discord.TextChannel):
            return await i.response.send_message("Choose a text channel for the role panel 💗", ephemeral=True)
        me = guild.me
        if me is None:
            return await i.response.send_message("CUTIE could not verify its server role. Please try again after the bot reconnects 💗", ephemeral=True)
        if not me.guild_permissions.manage_roles:
            return await i.response.send_message("CUTIE needs the Manage Roles permission to publish role panels 💗", ephemeral=True)
        valid = [r for r in self.roles if not r.is_default() and not r.managed and r < me.top_role]
        if not valid:
            return await i.response.send_message("None of the selected roles can be managed by CUTIE. Move CUTIE's bot role above them and try again 💗", ephemeral=True)
        if len(valid) != len(self.roles):
            return await i.response.send_message("Some selected roles are above CUTIE or managed by integrations. Move CUTIE's role higher or remove those roles from your selection, then publish again 🌷", ephemeral=True)
        perms = channel.permissions_for(me)
        if not perms.send_messages or not perms.embed_links or (self.panel_type == "reaction" and not perms.add_reactions):
            return await i.response.send_message("CUTIE needs Send Messages and Embed Links; React Studio also needs Add Reactions in the selected channel 💗", ephemeral=True)
        items = [(r.id, r.name[:80], ROLE_EMOJIS[n]) for n, r in enumerate(valid)]
        embed = discord.Embed(title=self.title, description=self.description or "Choose your roles below 💗", color=discord.Color(ACCENT))
        embed.set_footer(text="Choose what feels like you • CUTIE 🎀")
        log.info(
            "Role panel publish started: guild=%s channel=%s type=%s creator=%s roles=%s",
            guild.id, channel.id, self.panel_type, i.user.id, len(items),
        )
        await i.response.defer(ephemeral=True, thinking=True)
        msg = None
        try:
            if self.panel_type == "button":
                msg = await channel.send(embed=embed, view=ButtonRoleView(items))
            else:
                msg = await channel.send(embed=embed)
                for _, _, emoji in items:
                    await msg.add_reaction(emoji)
        except discord.Forbidden:
            log.exception(
                "Discord denied role panel publish: guild=%s channel=%s type=%s",
                guild.id, channel.id, self.panel_type,
            )
            if msg is not None:
                try:
                    await msg.delete()
                    log.info("Removed incomplete role panel after publish failure: message=%s", msg.id)
                except discord.HTTPException:
                    log.exception("Could not remove incomplete role panel message=%s", msg.id)
            return await i.followup.send(
                "CUTIE couldn't send or add reactions in that channel. Check View Channel, Send Messages, "
                "Embed Links, and for React Studio, Add Reactions permissions 💗",
                ephemeral=True,
            )
        except discord.NotFound:
            log.exception(
                "Role panel publish target not found: guild=%s channel=%s type=%s",
                guild.id, channel.id, self.panel_type,
            )
            if msg is not None:
                try:
                    await msg.delete()
                except discord.HTTPException:
                    log.exception("Could not remove incomplete role panel message=%s", msg.id)
            return await i.followup.send(
                "That publish channel couldn't be found by Discord. Please select a valid text channel and try again 🌷",
                ephemeral=True,
            )
        except discord.HTTPException as exc:
            log.exception(
                "Discord HTTP error while publishing role panel: guild=%s channel=%s type=%s status=%s code=%s",
                guild.id, channel.id, self.panel_type, exc.status, exc.code,
            )
            if msg is not None:
                try:
                    await msg.delete()
                    log.info("Removed incomplete role panel after HTTP failure: message=%s", msg.id)
                except discord.HTTPException:
                    log.exception("Could not remove incomplete role panel message=%s", msg.id)
            return await i.followup.send(
                f"Discord rejected the panel publish request (HTTP {exc.status}, code {exc.code}). "
                "The full error is recorded in CUTIE's hosting console; please check it and try again 🌷",
                ephemeral=True,
            )
        log.info(
            "Role panel message published: guild=%s channel=%s type=%s message=%s",
            guild.id, channel.id, self.panel_type, msg.id,
        )
        try:
            with db_session() as db:
                cur = db.execute("INSERT INTO role_panels(guild_id,panel_type,channel_id,message_id,title,description,created_by) VALUES(?,?,?,?,?,?,?)",
                    (guild.id, self.panel_type, channel.id, msg.id, self.title, self.description, i.user.id))
                panel_id = cur.lastrowid
                for role_id, label, emoji in items:
                    db.execute("INSERT INTO role_panel_items(panel_id,role_id,emoji,label) VALUES(?,?,?,?)", (panel_id, role_id, emoji, label))
                    if self.panel_type == "reaction":
                        db.execute("INSERT INTO reaction_role_map(guild_id,channel_id,message_id,emoji,role_id) VALUES(?,?,?,?,?)",
                            (guild.id, channel.id, msg.id, emoji, role_id))
        except sqlite3.Error:
            try:
                await msg.delete()
            except discord.HTTPException:
                log.exception("Failed to clean up orphan role panel message %s", msg.id)
            log.exception("Failed to save role panel %s to SQLite", msg.id)
            return await i.followup.send("The panel was sent, but CUTIE couldn't save its setup. I removed the public message; please try again 💗", ephemeral=True)
        success_msg = await i.followup.send(embed=role_embed("⏳ Publishing complete…", "🌸  →  💫  →  🎀\n\nCUTIE is finishing the panel setup 💗"), ephemeral=True, wait=True)
        await asyncio.sleep(0.35)
        await success_msg.edit(embed=role_success_embed(f"{self.panel_type.title()} Role Panel Published", f"Published in {channel.mention}!\nPanel ID: `{panel_id}`\nCUTIE will now manage role selections 💗"))


class RoleMultiSelect(discord.ui.RoleSelect):
    def __init__(self, panel_type):
        limit = 20 if panel_type == "reaction" else 25
        super().__init__(placeholder=f"🔎 Search roles (up to {limit})", min_values=1, max_values=limit, row=0)
    async def callback(self, i):
        self.view.roles = list(self.values)
        await animate_role_success(i, "Roles Selected", f"**{len(self.values)} role(s)** are ready for this panel 🌷")


class PublishChannelSelect(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(channel_types=[discord.ChannelType.text], placeholder="🔎 Search publish channel", min_values=1, max_values=1, row=1)
    async def callback(self, i):
        self.view.channel = self.values[0]
        await animate_role_success(i, "Publish Channel Set", f"Your role panel will be published in {self.values[0].mention} 🌸")


class ButtonRoleView(discord.ui.View):
    def __init__(self, items):
        super().__init__(timeout=None)
        panel_role_ids = [int(role_id) for role_id, _, _ in items[:25]]
        for role_id, label, emoji in items[:25]:
            self.add_item(ButtonRole(role_id, label[:80], emoji, panel_role_ids))

class ButtonRole(discord.ui.Button):
    def __init__(self, role_id, label, emoji, panel_role_ids):
        super().__init__(label=label, emoji=emoji or "🎀", style=discord.ButtonStyle.secondary, custom_id=f"cutie:role:{role_id}")
        self.role_id = int(role_id)
        self.panel_role_ids = [int(x) for x in panel_role_ids if int(x) != self.role_id]
    async def callback(self, i):
        role = i.guild.get_role(self.role_id) if i.guild else None
        if role is None:
            return await i.response.send_message("This role is no longer available. Please contact a server admin 🌷", ephemeral=True)
        me = i.guild.me
        if me is None or not me.guild_permissions.manage_roles:
            return await i.response.send_message("CUTIE needs the Manage Roles permission to assign roles 💗", ephemeral=True)
        if role.is_default() or role.managed or role >= me.top_role:
            return await i.response.send_message("CUTIE can't manage this role. Move the bot role above it in Server Settings 💗", ephemeral=True)
        try:
            if role in i.user.roles:
                await i.user.remove_roles(role, reason="CUTIE button role toggle")
                text = f"Role removed: {role.mention} 🌷"
            else:
                with db_session() as db:
                    panel = db.execute("SELECT exclusive_roles FROM role_panels WHERE guild_id=? AND message_id=?",
                        (i.guild_id, i.message.id if i.message else 0)).fetchone()
                exclusive = bool(panel["exclusive_roles"]) if panel else True
                old_roles = [i.guild.get_role(rid) for rid in self.panel_role_ids] if exclusive else []
                old_roles = [r for r in old_roles if r and r in i.user.roles and not r.managed and r < me.top_role]
                # Add the requested role first so a failed add never strips the
                # member's existing exclusive-panel role.
                await i.user.add_roles(role, reason="CUTIE button role toggle")
                removed_roles = []
                if old_roles:
                    try:
                        await i.user.remove_roles(*old_roles, reason="CUTIE exclusive role panel: replace previous choice")
                        removed_roles = old_roles
                    except discord.HTTPException:
                        log.exception("New button role added, but previous exclusive role removal failed: guild=%s member=%s role=%s",
                            i.guild_id, i.user.id, self.role_id)
                if old_roles and not removed_roles:
                    text = f"Role added: {role.mention} 🎀\\n⚠️ Your previous panel role could not be removed; please ask an admin to check permissions."
                elif removed_roles:
                    text = f"Role added: {role.mention} 🎀\\nPrevious role from this panel removed automatically."
                else:
                    text = f"Role added: {role.mention} 🎀"
            await animate_role_success(i, "Role Updated", text)
        except discord.Forbidden:
            await i.response.send_message("I don't have permission to manage that role. Check my Manage Roles permission and role position 💗", ephemeral=True)
        except discord.HTTPException as exc:
            log.exception("Button role action failed: guild=%s member=%s role=%s status=%s code=%s",
                i.guild_id, i.user.id, self.role_id, exc.status, exc.code)
            await i.response.send_message("Discord had a temporary issue changing that role. Please try again in a moment 🌷", ephemeral=True)


async def restore_button_views(bot):
    with db_session() as db:
        panels = db.execute("SELECT panel_id,message_id FROM role_panels WHERE panel_type='button'").fetchall()
        for panel in panels:
            items = db.execute("SELECT role_id,label,emoji FROM role_panel_items WHERE panel_id=?", (panel["panel_id"],)).fetchall()
            if items:
                bot.add_view(ButtonRoleView([(r["role_id"], r["label"], r["emoji"]) for r in items]), message_id=panel["message_id"])


async def handle_raw_reaction(bot, payload, adding):
    if payload.guild_id is None or (adding and payload.member and payload.member.bot):
        return
    emoji = str(payload.emoji)
    with db_session() as db:
        row = db.execute("SELECT role_id FROM reaction_role_map WHERE guild_id=? AND channel_id=? AND message_id=? AND emoji=?",
            (payload.guild_id, payload.channel_id, payload.message_id, emoji)).fetchone()
        panel_roles = db.execute("SELECT role_id FROM reaction_role_map WHERE guild_id=? AND channel_id=? AND message_id=?",
            (payload.guild_id, payload.channel_id, payload.message_id)).fetchall()
        panel = db.execute("SELECT exclusive_roles FROM role_panels WHERE guild_id=? AND channel_id=? AND message_id=?",
            (payload.guild_id, payload.channel_id, payload.message_id)).fetchone()
        exclusive = bool(panel["exclusive_roles"]) if panel else True
    if not row:
        return
    guild = bot.get_guild(payload.guild_id)
    if guild is None:
        return
    member = payload.member if adding else guild.get_member(payload.user_id)
    if adding and member is None:
        try:
            member = await guild.fetch_member(payload.user_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return
    role = guild.get_role(row["role_id"])
    me = guild.me
    if me is None or not me.guild_permissions.manage_roles:
        return
    if member is None or member.bot or role is None or role.is_default() or role.managed or role >= me.top_role:
        return
    try:
        if adding:
            # Clear previous choices only when this panel's saved setting is enabled.
            other_roles = [guild.get_role(x["role_id"]) for x in panel_roles if x["role_id"] != role.id] if exclusive else []
            other_roles = [r for r in other_roles if r and r in member.roles and not r.managed and r < me.top_role]
            if other_roles:
                await member.remove_roles(*other_roles, reason="CUTIE exclusive reaction panel: replace previous choice")
            await member.add_roles(role, reason="CUTIE reaction role")
        else:
            await member.remove_roles(role, reason="CUTIE reaction role removed")
    except discord.Forbidden:
        log.warning("Missing role permission for reaction role in guild %s", guild.id)


class RoleReactCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
    @app_commands.command(name="role-setup", description="Open CUTIE Role Setup control panel")
    @app_commands.guild_only()
    async def role_react(self, i: discord.Interaction):
        if not has_role_react_access(i):
            return await i.response.send_message("You need Manage Server permission or the configured CUTIE Role React Manager role 💗", ephemeral=True)
        await i.response.send_message(embed=role_embed(), view=RoleReactHome(i.guild_id), ephemeral=True)



async def setup(bot):
    await init_role_db()
    await bot.add_cog(RoleReactCog(bot))
    await restore_button_views(bot)
