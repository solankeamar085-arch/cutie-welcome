import logging
import sqlite3
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from config import DB_PATH

log = logging.getLogger("cutie.roles")
ACCENT = 0xECA9D2
ROLE_DB = Path(DB_PATH)


def connect():
    ROLE_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(ROLE_DB)
    db.row_factory = sqlite3.Row
    return db


async def init_role_db():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS role_panels (
                panel_id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                panel_type TEXT NOT NULL,
                channel_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                created_by INTEGER NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS role_panel_items (
                item_id INTEGER PRIMARY KEY AUTOINCREMENT,
                panel_id INTEGER NOT NULL,
                role_id INTEGER NOT NULL,
                emoji TEXT NOT NULL DEFAULT '🎀',
                label TEXT NOT NULL,
                UNIQUE(panel_id, role_id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS reaction_role_map (
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                emoji TEXT NOT NULL,
                role_id INTEGER NOT NULL,
                PRIMARY KEY(channel_id, message_id, emoji)
            )
        """)


def role_embed(title="🎀 CUTIE • Role React Studio", description=None):
    e = discord.Embed(
        title=title,
        description=description or "A sweet little space to create and manage server roles 🌸\nChoose a studio below and customize your role panels 💗",
        color=discord.Color(ACCENT),
    )
    e.set_footer(text="Private admin controls • CUTIE ♡")
    return e


def admin_check(interaction):
    return interaction.guild_id is not None and interaction.user.guild_permissions.manage_guild


class RoleReactHome(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not admin_check(i):
            await i.response.send_message("Manage Server permission is needed for CUTIE Role Studio 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Button Studio", emoji="🔘", style=discord.ButtonStyle.primary, row=0)
    async def button_studio(self, i, b):
        await i.response.edit_message(
            embed=role_embed("🎀 CUTIE • Button Studio", "Create role panels with clickable buttons, then publish them in a server channel 🌷"),
            view=StudioPanel(self.guild_id, "button"),
        )

    @discord.ui.button(label="React Studio", emoji="🌸", style=discord.ButtonStyle.secondary, row=0)
    async def react_studio(self, i, b):
        await i.response.edit_message(
            embed=role_embed("🌸 CUTIE • React Studio", "Create emoji reaction role panels. Members react to receive a role and remove their reaction to give it back 💗"),
            view=StudioPanel(self.guild_id, "reaction"),
        )

    @discord.ui.button(label="Role Panel Manager", emoji="🗂️", style=discord.ButtonStyle.secondary, row=1)
    async def manager(self, i, b):
        with connect() as db:
            rows = db.execute("SELECT panel_id,panel_type,title,channel_id,message_id FROM role_panels WHERE guild_id=? ORDER BY panel_id DESC LIMIT 20", (self.guild_id,)).fetchall()
        if not rows:
            return await i.response.send_message("No role panels yet 🌷 Create one in Button Studio or React Studio first.", ephemeral=True)
        text = "\n".join(f"**#{r['panel_id']} • {r['title']}** — {r['panel_type'].title()} • <#{r['channel_id']}> • message `{r['message_id']}`" for r in rows)
        await i.response.send_message(embed=role_embed("🗂️ CUTIE • Role Panel Manager", text), ephemeral=True)

    @discord.ui.button(label="Home", emoji="🏠", style=discord.ButtonStyle.secondary, row=4)
    async def home(self, i, b):
        await i.response.edit_message(embed=role_embed(), view=self)


class StudioPanel(discord.ui.View):
    def __init__(self, guild_id, panel_type):
        super().__init__(timeout=600)
        self.guild_id = guild_id
        self.panel_type = panel_type
        self.add_item(RoleChannelSelect())

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not admin_check(i):
            await i.response.send_message("Manage Server permission is needed for these controls 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Create Panel", emoji="✨", style=discord.ButtonStyle.success, row=1)
    async def create(self, i, b):
        await i.response.send_modal(RolePanelModal(self.guild_id, self.panel_type, i.user.id))

    @discord.ui.button(label="Home", emoji="🏠", style=discord.ButtonStyle.secondary, row=4)
    async def home(self, i, b):
        await i.response.edit_message(embed=role_embed(), view=RoleReactHome(self.guild_id))

    @discord.ui.button(label="Refresh", emoji="🔄", style=discord.ButtonStyle.secondary, row=4)
    async def refresh(self, i, b):
        await i.response.edit_message(embed=role_embed(
            "🎀 CUTIE • Button Studio" if self.panel_type == "button" else "🌸 CUTIE • React Studio",
            "Panel refreshed. Choose Create Panel to make a new role panel 💗"
        ), view=self)


class RoleChannelSelect(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(channel_types=[discord.ChannelType.text], placeholder="📍 Select publish channel", min_values=1, max_values=1)
    async def callback(self, i):
        if not admin_check(i):
            return await i.response.send_message("Manage Server permission is needed 💗", ephemeral=True)
        self.view.publish_channel_id = self.values[0].id
        await i.response.send_message(f"Publish channel set to {self.values[0].mention} 🌷", ephemeral=True)


class RolePanelModal(discord.ui.Modal):
    def __init__(self, guild_id, panel_type, user_id):
        super().__init__(title="🎀 Create Button Role Panel" if panel_type == "button" else "🌸 Create Reaction Role Panel")
        self.guild_id, self.panel_type, self.user_id = guild_id, panel_type, user_id
        self.panel_title = discord.ui.TextInput(label="Panel title", max_length=100, default="Choose your roles 🎀")
        self.description = discord.ui.TextInput(label="Panel description", style=discord.TextStyle.paragraph, max_length=900, required=False, default="Tap a button or react below to pick your roles 💗")
        self.add_item(self.panel_title)
        self.add_item(self.description)

    async def on_submit(self, i):
        if i.guild_id != self.guild_id or i.user.id != self.user_id or not admin_check(i):
            return await i.response.send_message("This setup belongs to its creator and server. Manage Server permission is required 💗", ephemeral=True)
        await i.response.send_message(
            embed=role_embed("🌷 Panel Draft Created", f"**{discord.utils.escape_markdown(self.panel_title.value)}**\n{discord.utils.escape_markdown(self.description.value)}\n\nNext: add role mappings and publish from the studio. This draft is not public yet 💗"),
            ephemeral=True,
        )


class ButtonRoleView(discord.ui.View):
    def __init__(self, items):
        super().__init__(timeout=None)
        for role_id, label, emoji in items[:25]:
            self.add_item(ButtonRole(role_id, label[:80], emoji))


class ButtonRole(discord.ui.Button):
    def __init__(self, role_id, label, emoji):
        super().__init__(label=label, emoji=emoji or "🎀", style=discord.ButtonStyle.secondary, custom_id=f"cutie:role:{role_id}")
        self.role_id = int(role_id)

    async def callback(self, i):
        role = i.guild.get_role(self.role_id) if i.guild else None
        if role is None:
            return await i.response.send_message("This role is no longer available. Please contact a server admin 🌷", ephemeral=True)
        if role.is_default() or role.managed or role >= i.guild.me.top_role:
            return await i.response.send_message("CUTIE can't manage this role. Move the bot role above it in Server Settings 💗", ephemeral=True)
        try:
            if role in i.user.roles:
                await i.user.remove_roles(role, reason="CUTIE button role toggle")
                text = f"Role removed: {role.mention} 🌷"
            else:
                await i.user.add_roles(role, reason="CUTIE button role toggle")
                text = f"Role added: {role.mention} 🎀"
            await i.response.send_message(text, ephemeral=True)
        except discord.Forbidden:
            await i.response.send_message("I don't have permission to manage that role. Check my Manage Roles permission and role position 💗", ephemeral=True)


async def restore_button_views(bot):
    with connect() as db:
        panels = db.execute("SELECT panel_id,message_id FROM role_panels WHERE panel_type='button'").fetchall()
        for panel in panels:
            items = db.execute("SELECT role_id,label,emoji FROM role_panel_items WHERE panel_id=?", (panel["panel_id"],)).fetchall()
            if items:
                bot.add_view(ButtonRoleView([(r["role_id"], r["label"], r["emoji"]) for r in items]), message_id=panel["message_id"])


async def on_raw_reaction_role(payload, add):
    if payload.guild_id is None or payload.member and payload.member.bot:
        return
    emoji = str(payload.emoji)
    with connect() as db:
        row = db.execute("SELECT role_id FROM reaction_role_map WHERE guild_id=? AND channel_id=? AND message_id=? AND emoji=?",
                         (payload.guild_id, payload.channel_id, payload.message_id, emoji)).fetchone()
    if not row:
        return
    guild = bot_guild = payload.member.guild if payload.member else None
    if guild is None:
        return
    member = guild.get_member(payload.user_id)
    role = guild.get_role(row["role_id"])
    if member is None or role is None or member.bot or role.is_default() or role.managed or role >= guild.me.top_role:
        return
    try:
        if add:
            await member.add_roles(role, reason="CUTIE reaction role")
        else:
            await member.remove_roles(role, reason="CUTIE reaction role removed")
    except discord.Forbidden:
        log.warning("Missing role permission for reaction role in guild %s", guild.id)


class RoleReactCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="role-react", description="Open CUTIE Button Studio and React Studio")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def role_react(self, i: discord.Interaction):
        await i.response.send_message(embed=role_embed(), view=RoleReactHome(i.guild_id), ephemeral=True)


async def setup(bot):
    await init_role_db()
    await bot.add_cog(RoleReactCog(bot))
    await restore_button_views(bot)
