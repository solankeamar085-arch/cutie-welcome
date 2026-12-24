"""Interactive panel for creating and assigning CUTIE's important server roles."""
import discord
from discord import app_commands

ACCENT = 0xECA9D2
ROLE_DEFINITIONS = [
    ("👑 Owner", discord.Permissions(administrator=True)),
    ("🏛️ Founder", discord.Permissions(manage_guild=True, manage_roles=True, manage_channels=True, manage_messages=True, kick_members=True, ban_members=True, moderate_members=True, view_audit_log=True)),
    ("🤝 Co-Founder", discord.Permissions(manage_roles=True, manage_channels=True, manage_messages=True, kick_members=True, moderate_members=True, view_audit_log=True)),
    ("🛡️ Admin", discord.Permissions(manage_roles=True, manage_channels=True, manage_messages=True, kick_members=True, ban_members=True, moderate_members=True, view_audit_log=True)),
    ("⚙️ Administrator", discord.Permissions(manage_messages=True, manage_channels=True, manage_roles=True, moderate_members=True, view_audit_log=True)),
    ("🔨 Head Moderator", discord.Permissions(manage_messages=True, kick_members=True, moderate_members=True, view_audit_log=True)),
    ("🔧 Moderator", discord.Permissions(manage_messages=True, moderate_members=True, view_audit_log=True)),
    ("📋 Head Manager", discord.Permissions(manage_channels=True, manage_messages=True, view_audit_log=True)),
    ("🗂️ Manager", discord.Permissions(manage_messages=True, view_audit_log=True)),
    ("🧑‍💼 Staff", discord.Permissions(manage_messages=True, view_audit_log=True)),
    ("🎧 Support Team", discord.Permissions(manage_messages=True)),
    ("🆘 Helper", discord.Permissions(moderate_members=True)),
    ("🔇 Mute Role", discord.Permissions()),
    ("🤖 Bot Role", discord.Permissions(view_channels=True, send_messages=True, embed_links=True, attach_files=True, read_message_history=True)),
]
ROLE_NAMES = {name for name, _ in ROLE_DEFINITIONS}


def role_embed(guild):
    embed = discord.Embed(
        title="୨୧ CUTIE • Important Roles Studio",
        description=("Create all 14 presets with one click, then select a member and a role below to assign it.\n"
                    "♡ Existing matching roles are reused, not duplicated.\n"
                    "🔐 Only the Discord server owner can assign Owner. Set CUTIE's bot role above roles it manages."),
        color=discord.Color(ACCENT),
    )
    lines = []
    for name, perms in ROLE_DEFINITIONS:
        if perms.administrator:
            tier = "Full server admin"
        elif perms.manage_guild:
            tier = "Server configuration + moderation"
        elif perms.manage_roles or perms.manage_channels:
            tier = "Role / channel management"
        elif perms.kick_members or perms.ban_members or perms.moderate_members:
            tier = "Moderation"
        elif name == "🔇 Muted":
            tier = "Restricted chat / voice"
        else:
            tier = "Support / basic staff tools"
        lines.append(f"{name} — *{tier}*")
    embed.add_field(name="🧩 14 Role Presets", value="\n".join(lines), inline=False)
    embed.set_footer(text="CUTIE • Preset permissions • Discord role hierarchy applies ♡")
    return embed


class MemberPicker(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(placeholder="👤 Select a member…", min_values=1, max_values=1, custom_id="cutie:imp_roles:member")

    async def callback(self, interaction):
        self.view.selected_member = self.values[0]
        await interaction.response.send_message(f"Member selected: {self.values[0].mention} 💗", ephemeral=True)


class RolePicker(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(placeholder="🎭 Select one CUTIE preset role…", min_values=1, max_values=1, custom_id="cutie:imp_roles:role")

    async def callback(self, interaction):
        self.view.selected_role = self.values[0]
        await interaction.response.send_message(f"Role selected: {self.values[0].mention} ✨", ephemeral=True)


class ImportantRolesView(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.selected_member = None
        self.selected_role = None
        self.add_item(MemberPicker())
        self.add_item(RolePicker())

    async def interaction_check(self, interaction):
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This roles panel belongs to another server.", ephemeral=True)
            return False
        if not interaction.user.guild_permissions.manage_roles and interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message("You need Manage Roles permission to use this panel.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Create 14 Roles", emoji="✨", style=discord.ButtonStyle.success, row=2)
    async def create_roles(self, interaction, button):
        guild = interaction.guild
        if not guild.me.guild_permissions.manage_roles:
            return await interaction.response.send_message("CUTIE needs the Manage Roles permission first.", ephemeral=True)
        created, reused, failed = [], [], []
        for name, permissions in ROLE_DEFINITIONS:
            if discord.utils.get(guild.roles, name=name):
                reused.append(name)
                continue
            try:
                await guild.create_role(name=name, permissions=permissions, mentionable=False,
                    hoist=name in {"👑 Owner", "🏛️ Founder", "🤝 Co-Founder", "🛡️ Admin", "🔨 Head Moderator"},
                    reason=f"CUTIE Important Roles panel used by {interaction.user}")
                created.append(name)
                if name == "🔇 Mute Role":
                    mute_role = discord.utils.get(guild.roles, name=name)
                    if mute_role:
                        deny = discord.PermissionOverwrite(send_messages=False, add_reactions=False, speak=False, connect=False)
                        for channel in guild.channels:
                            try:
                                await channel.set_permissions(mute_role, overwrite=deny, reason="CUTIE Mute Role channel restrictions")
                            except discord.Forbidden:
                                failed.append(f"Mute overwrite in #{channel.name} (permission)")
                            except discord.HTTPException:
                                failed.append(f"Mute overwrite in #{channel.name} (Discord API error)")
            except discord.Forbidden:
                failed.append(f"{name} (permission / role hierarchy)")
            except discord.HTTPException:
                failed.append(f"{name} (Discord API error)")
        result = f"✨ Created: **{len(created)}**\n♻️ Already existed: **{len(reused)}**"
        if failed:
            result += "\n⚠️ Failed: " + ", ".join(failed)
        await interaction.response.send_message(result, ephemeral=True)

    @discord.ui.button(label="Assign Selected Role", emoji="🎁", style=discord.ButtonStyle.primary, row=2)
    async def assign_role(self, interaction, button):
        member, role = self.selected_member, self.selected_role
        if member is None or role is None:
            return await interaction.response.send_message("First select a member and a role from the menus above. 💗", ephemeral=True)
        if role.name not in ROLE_NAMES:
            return await interaction.response.send_message("Only roles from the CUTIE preset list can be assigned here.", ephemeral=True)
        if role.name in {"👑 Owner", "🏛️ Founder", "🤝 Co-Founder", "🛡️ Admin", "⚙️ Administrator"} and interaction.user.id != interaction.guild.owner_id:
            return await interaction.response.send_message("Only this Discord server's owner can assign Owner / Founder / Admin-tier roles. 🔐", ephemeral=True)
        if role >= interaction.guild.me.top_role:
            return await interaction.response.send_message("Move CUTIE's bot role above this role in Server Settings → Roles, then retry.", ephemeral=True)
        if member.top_role >= interaction.guild.me.top_role:
            return await interaction.response.send_message("CUTIE cannot manage this member because their highest role is above or equal to the bot's role.", ephemeral=True)
        try:
            await member.add_roles(role, reason=f"CUTIE Important Roles panel used by {interaction.user}")
            await interaction.response.send_message(f"✅ Assigned {role.mention} to {member.mention}.", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("Discord blocked the role change. Check Manage Roles and role hierarchy.", ephemeral=True)
        except discord.HTTPException:
            await interaction.response.send_message("Discord API error while assigning the role. Please retry.", ephemeral=True)


@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_roles=True)
async def imp_roles_command(interaction):
    await interaction.response.send_message(embed=role_embed(interaction.guild),
        view=ImportantRolesView(interaction.guild_id), ephemeral=True)


def register_command(bot):
    group = app_commands.Group(name="imp", description="Important server roles panel")
    group.add_command(app_commands.Command(name="roles", description="Create and assign CUTIE's 14 important role presets", callback=imp_roles_command))
    bot.tree.add_command(group)
