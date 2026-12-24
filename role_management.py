"""Interactive role-management tools opened from CUTIE /protection.

All actions are server-scoped, permission-gated, hierarchy-checked and explicit.
Dangerous permissions (Administrator, Manage Server/Roles, etc.) are never granted
by presets. Existing Button/Reaction Role panels are separate and untouched.
"""
from __future__ import annotations

import logging
import re

import discord
from success_messages import animate_interaction_success

log = logging.getLogger("cutie.role_management")
ACCENT = 0xECA9D2
SAFE_PRESETS = {
    "none": ("No extra permissions", discord.Permissions.none()),
    "member": ("Member — basic community permissions", discord.Permissions(
        view_channel=True, send_messages=True, read_message_history=True,
        add_reactions=True, use_external_emojis=True, attach_files=True,
        embed_links=True, connect=True, speak=True,
    )),
    "helper": ("Helper — member tools + manage messages", discord.Permissions(
        view_channel=True, send_messages=True, read_message_history=True,
        add_reactions=True, attach_files=True, embed_links=True,
        manage_messages=True, connect=True, speak=True,
    )),
    "moderator": ("Moderator — member tools + moderation basics", discord.Permissions(
        view_channel=True, send_messages=True, read_message_history=True,
        add_reactions=True, attach_files=True, embed_links=True,
        manage_messages=True, kick_members=True, ban_members=True,
        moderate_members=True, connect=True, speak=True,
    )),
}


def role_embed(title="🛡️ CUTIE • Role Management", description="Create and manage server roles from one private control panel.\n\n🌷 Create roles • Edit name/color/permissions • Delete roles • View role list\n\n**Safety:** CUTIE checks your Manage Roles permission and both role hierarchies. High-risk server permissions are never included in presets."):
    embed = discord.Embed(title=title, description=description, color=discord.Color(ACCENT))
    embed.set_footer(text="Private server controls • CUTIE Protection")
    return embed


def can_manage(interaction: discord.Interaction, guild_id: int) -> bool:
    return bool(interaction.guild and interaction.guild_id == guild_id and interaction.user.guild_permissions.manage_roles)


def bot_can_manage(guild: discord.Guild, role: discord.Role | None = None) -> bool:
    me = guild.me
    return bool(me and me.guild_permissions.manage_roles and (role is None or (
        not role.is_default() and not role.managed and role < me.top_role
    )))


def parse_color(value: str) -> discord.Color:
    raw = value.strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        raise ValueError("Use a valid HEX color like #ECA9D7.")
    return discord.Color(int(raw, 16))


def safe_role(role: discord.Role) -> bool:
    return not role.is_default() and not role.managed


class RoleManagementHome(discord.ui.View):
    def __init__(self, guild_id: int, actor_id: int):
        super().__init__(timeout=300)
        self.guild_id, self.actor_id = guild_id, actor_id

    async def interaction_check(self, i: discord.Interaction) -> bool:
        if i.user.id != self.actor_id or not can_manage(i, self.guild_id):
            await i.response.send_message("Only the panel owner with Manage Roles can use these controls.", ephemeral=True)
            return False
        if not bot_can_manage(i.guild):
            await i.response.send_message("CUTIE needs the Manage Roles permission. Please check its server permissions.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Create Role", emoji="➕", style=discord.ButtonStyle.success, row=0)
    async def create_role(self, i: discord.Interaction, button: discord.ui.Button):
        await i.response.send_modal(CreateRoleModal(self.guild_id, self.actor_id))

    @discord.ui.button(label="Edit Role", emoji="✏️", style=discord.ButtonStyle.primary, row=0)
    async def edit_role(self, i: discord.Interaction, button: discord.ui.Button):
        await i.response.send_message(embed=role_embed("✏️ Select a Role to Edit", "Choose a normal server role below. You can update its name, color and safe permission preset."), view=EditRoleSelectView(self.guild_id, self.actor_id), ephemeral=True)

    @discord.ui.button(label="Delete Role", emoji="🗑️", style=discord.ButtonStyle.danger, row=1)
    async def delete_role(self, i: discord.Interaction, button: discord.ui.Button):
        await i.response.send_message(embed=role_embed("🗑️ Select a Role to Delete", "Select the role you want to delete. CUTIE will show a confirmation step before deleting it."), view=DeleteRoleSelectView(self.guild_id, self.actor_id), ephemeral=True)

    @discord.ui.button(label="Role List", emoji="📋", style=discord.ButtonStyle.secondary, row=1)
    async def role_list(self, i: discord.Interaction, button: discord.ui.Button):
        roles = sorted((r for r in i.guild.roles if safe_role(r)), key=lambda r: r.position, reverse=True)
        lines = [f"{r.mention} · Color `#{r.color.value:06X}` · {len(r.members)} member(s)" for r in roles[:35]]
        if len(roles) > 35:
            lines.append(f"…and {len(roles)-35} more role(s).")
        embed = role_embed("📋 CUTIE • Server Role List", "\n".join(lines) if lines else "No regular server roles found.")
        embed.set_footer(text=f"Showing {min(len(roles),35)} of {len(roles)} roles • Refresh by reopening this panel")
        await i.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Home / Refresh", emoji="🏠", style=discord.ButtonStyle.secondary, row=2)
    async def home(self, i: discord.Interaction, button: discord.ui.Button):
        await i.response.edit_message(embed=role_embed(), view=RoleManagementHome(self.guild_id, self.actor_id))


class RoleManagementButton(discord.ui.Button):
    def __init__(self, guild: discord.Guild, actor_id: int):
        self.guild_id, self.actor_id = guild.id, actor_id
        super().__init__(label="Role Management", emoji="🎭", style=discord.ButtonStyle.primary, row=4)

    async def callback(self, i: discord.Interaction):
        if not can_manage(i, self.guild_id) or i.user.id != self.actor_id:
            return await i.response.send_message("Manage Roles permission is required. Start /protection again to open your own panel.", ephemeral=True)
        if not bot_can_manage(i.guild):
            return await i.response.send_message("CUTIE needs the Manage Roles permission before it can create or edit roles.", ephemeral=True)
        await i.response.send_message(embed=role_embed(), view=RoleManagementHome(self.guild_id, self.actor_id), ephemeral=True)


class CreateRoleModal(discord.ui.Modal, title="CUTIE • Create Server Role"):
    name = discord.ui.TextInput(label="Role name", max_length=100, min_length=1, placeholder="e.g. Community Helper")
    color = discord.ui.TextInput(label="HEX color", max_length=7, min_length=6, required=False, default="#ECA9D7")
    preset = discord.ui.TextInput(label="Preset: none/member/helper/moderator", max_length=12, required=False, default="none")

    def __init__(self, guild_id: int, actor_id: int):
        super().__init__(timeout=120)
        self.guild_id, self.actor_id = guild_id, actor_id

    async def on_submit(self, i: discord.Interaction):
        if i.user.id != self.actor_id or not can_manage(i, self.guild_id) or not bot_can_manage(i.guild):
            return await i.response.send_message("Manage Roles permission and CUTIE role hierarchy are required.", ephemeral=True)
        try:
            color = parse_color(self.color.value or "#ECA9D7")
            preset_key = (self.preset.value or "none").strip().lower()
            if preset_key not in SAFE_PRESETS:
                raise ValueError("Preset must be none, member, helper or moderator.")
        except ValueError as exc:
            return await i.response.send_message(str(exc), ephemeral=True)
        try:
            role = await i.guild.create_role(name=self.name.value.strip(), color=color,
                permissions=SAFE_PRESETS[preset_key][1], mentionable=False, hoist=False,
                reason=f"CUTIE Role Management by {i.user} ({i.user.id})")
            await animate_interaction_success(i, "Role Created!", f"Created {role.mention}\n**Color:** `#{role.color.value:06X}`\n**Preset:** {SAFE_PRESETS[preset_key][0]}\n\nRole position is set by Discord at creation. Move it in Server Settings if needed.", ACCENT, "🎀  ✧  🛡️  ✧  💗")
        except discord.Forbidden:
            await i.response.send_message("Discord blocked role creation. Check CUTIE's Manage Roles permission and highest role position.", ephemeral=True)
        except discord.HTTPException as exc:
            log.exception("Role creation failed in guild %s", self.guild_id)
            await i.response.send_message(f"Discord could not create the role (HTTP {exc.status}). Please try again.", ephemeral=True)


class EditRoleSelectView(discord.ui.View):
    def __init__(self, guild_id: int, actor_id: int):
        super().__init__(timeout=180)
        self.guild_id, self.actor_id = guild_id, actor_id
        self.add_item(EditRoleSelect(guild_id, actor_id))


class EditRoleSelect(discord.ui.RoleSelect):
    def __init__(self, guild_id: int, actor_id: int):
        super().__init__(placeholder="Select a role to edit", min_values=1, max_values=1)
        self.guild_id, self.actor_id = guild_id, actor_id

    async def callback(self, i: discord.Interaction):
        role = self.values[0]
        if not can_manage(i, self.guild_id) or i.user.id != self.actor_id or not bot_can_manage(i.guild, role) or not safe_role(role):
            return await i.response.send_message("This role can't be edited. Check your permissions and CUTIE's role hierarchy.", ephemeral=True)
        await i.response.send_modal(EditRoleModal(self.guild_id, self.actor_id, role.id, role.name, role.color.value))


class EditRoleModal(discord.ui.Modal, title="CUTIE • Edit Role"):
    name = discord.ui.TextInput(label="New role name", max_length=100, min_length=1)
    color = discord.ui.TextInput(label="HEX color", max_length=7, min_length=6)
    preset = discord.ui.TextInput(label="Preset: none/member/helper/moderator", max_length=12, required=False, default="none")

    def __init__(self, guild_id: int, actor_id: int, role_id: int, current_name: str, current_color: int):
        super().__init__(timeout=120)
        self.guild_id, self.actor_id, self.role_id = guild_id, actor_id, role_id
        self.name.default = current_name
        self.color.default = f"#{current_color:06X}"

    async def on_submit(self, i: discord.Interaction):
        if not can_manage(i, self.guild_id) or i.user.id != self.actor_id:
            return await i.response.send_message("Manage Roles permission is required.", ephemeral=True)
        role = i.guild.get_role(self.role_id)
        if role is None or not safe_role(role) or not bot_can_manage(i.guild, role):
            return await i.response.send_message("Role is missing or outside CUTIE's editable hierarchy. No changes made.", ephemeral=True)
        try:
            color = parse_color(self.color.value)
            preset_key = (self.preset.value or "none").strip().lower()
            if preset_key not in SAFE_PRESETS:
                raise ValueError("Preset must be none, member, helper or moderator.")
        except ValueError as exc:
            return await i.response.send_message(str(exc), ephemeral=True)
        try:
            await role.edit(name=self.name.value.strip(), color=color, permissions=SAFE_PRESETS[preset_key][1],
                reason=f"CUTIE Role Management edit by {i.user} ({i.user.id})")
            await animate_interaction_success(i, "Role Updated!", f"Role **{discord.utils.escape_markdown(self.name.value.strip())}** saved.\n**Color:** `{color}`\n**Preset:** {SAFE_PRESETS[preset_key][0]}\n\nNote: the preset replaces the role's permission set with this safe preset. Existing custom permissions are not retained.", ACCENT, "✏️  ✧  🛡️  ✧  💗")
        except discord.Forbidden:
            await i.response.send_message("Discord blocked the role edit. Check Manage Roles and hierarchy.", ephemeral=True)
        except discord.HTTPException as exc:
            log.exception("Role edit failed in guild %s", self.guild_id)
            await i.response.send_message(f"Discord could not update the role (HTTP {exc.status}). Please try again.", ephemeral=True)


class DeleteRoleSelectView(discord.ui.View):
    def __init__(self, guild_id: int, actor_id: int):
        super().__init__(timeout=180)
        self.guild_id, self.actor_id = guild_id, actor_id
        self.add_item(DeleteRoleSelect(guild_id, actor_id))


class DeleteRoleSelect(discord.ui.RoleSelect):
    def __init__(self, guild_id: int, actor_id: int):
        super().__init__(placeholder="Select a role to delete", min_values=1, max_values=1)
        self.guild_id, self.actor_id = guild_id, actor_id

    async def callback(self, i: discord.Interaction):
        role = self.values[0]
        if not can_manage(i, self.guild_id) or i.user.id != self.actor_id or not safe_role(role) or not bot_can_manage(i.guild, role):
            return await i.response.send_message("This role can't be deleted. Check your permissions and CUTIE's role hierarchy.", ephemeral=True)
        await i.response.send_message(embed=role_embed("⚠️ Confirm Role Deletion", f"Are you sure you want to delete **{discord.utils.escape_markdown(role.name)}**?\n\nRole ID: `{role.id}`\nMembers will lose this role. This cannot be undone."), view=DeleteRoleConfirm(self.guild_id, self.actor_id, role.id), ephemeral=True)


class DeleteRoleConfirm(discord.ui.View):
    def __init__(self, guild_id: int, actor_id: int, role_id: int):
        super().__init__(timeout=60)
        self.guild_id, self.actor_id, self.role_id = guild_id, actor_id, role_id
        self.done = False

    @discord.ui.button(label="Confirm Delete", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def confirm(self, i: discord.Interaction, button: discord.ui.Button):
        if self.done:
            return await i.response.send_message("This delete confirmation has already been used.", ephemeral=True)
        self.done = True
        if not can_manage(i, self.guild_id) or i.user.id != self.actor_id:
            return await i.response.send_message("Manage Roles permission is required.", ephemeral=True)
        role = i.guild.get_role(self.role_id)
        if role is None or not safe_role(role) or not bot_can_manage(i.guild, role):
            return await i.response.send_message("Role is missing or no longer editable. No action taken.", ephemeral=True)
        try:
            await role.delete(reason=f"CUTIE Role Management confirmed delete by {i.user} ({i.user.id})")
            await i.response.edit_message(embed=role_embed("⏳ Deleting role…", "🌸  →  💫  →  🎀\n\nDiscord confirmed the role was deleted."), view=None)
        except discord.Forbidden:
            await i.response.send_message("Discord blocked role deletion. Check CUTIE's Manage Roles permission and hierarchy.", ephemeral=True)
        except discord.HTTPException as exc:
            log.exception("Role deletion failed in guild %s", self.guild_id)
            await i.response.send_message(f"Discord could not delete the role (HTTP {exc.status}). Please try again.", ephemeral=True)

    @discord.ui.button(label="Cancel", emoji="↩️", style=discord.ButtonStyle.secondary)
    async def cancel(self, i: discord.Interaction, button: discord.ui.Button):
        if i.user.id != self.actor_id:
            return await i.response.send_message("Only the panel owner can cancel this.", ephemeral=True)
        self.done = True
        await i.response.edit_message(embed=role_embed("Delete Cancelled", "No role was deleted."), view=None)
