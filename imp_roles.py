"""Owner-locked studio for creating and assigning CUTIE's 14 role presets.

The panel intentionally does not mass-apply channel overwrites: those can replace
existing custom permission rules. Configure the Mute Role per channel manually.
"""
import discord
from success_messages import animate_interaction_success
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
    ("🤖 Bot Role", discord.Permissions(view_channel=True, send_messages=True, embed_links=True, attach_files=True, read_message_history=True)),
]
ROLE_NAMES = {name for name, _ in ROLE_DEFINITIONS}
OWNER_ONLY_NAMES = {"👑 Owner", "🏛️ Founder", "🤝 Co-Founder", "🛡️ Admin", "⚙️ Administrator"}


def role_embed():
    embed = discord.Embed(
        title="୨୧ CUTIE • Important Roles Studio",
        description=(
            "Create all 14 role presets with one click, then select a member and role below to assign.\n"
            "♡ Matching existing roles are reused, not duplicated.\n"
            "🔐 Only the Discord server owner can open/use this panel and assign privileged roles.\n"
            "⚠️ Mute Role has no permissions by default. Set channel overwrites manually to avoid replacing existing rules."
        ),
        color=discord.Color(ACCENT),
    )
    embed.add_field(name="🧩 14 Role Presets", value="\n".join(f"{name} — " + ("Full Administrator" if perms.administrator else "Server / role management" if perms.manage_guild or perms.manage_roles else "Channel management" if perms.manage_channels else "Moderation" if perms.kick_members or perms.ban_members or perms.moderate_members else "Support / basic staff" if name != "🔇 Mute Role" else "Restricted chat (configure per channel)") for name, perms in ROLE_DEFINITIONS), inline=False)
    embed.set_footer(text="CUTIE • Owner-locked role setup • Discord role hierarchy applies ♡")
    return embed


class MemberPicker(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(placeholder="👤 Select a server member…", min_values=1, max_values=1, custom_id="cutie:imp_roles:member")

    async def callback(self, interaction):
        self.view.selected_member_id = self.values[0].id
        await interaction.response.send_message(f"Member selected: {self.values[0].mention} 💗", ephemeral=True)


class RolePicker(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(placeholder="🎭 Select one CUTIE preset role…", min_values=1, max_values=1, custom_id="cutie:imp_roles:role")

    async def callback(self, interaction):
        self.view.selected_role_id = self.values[0].id
        await interaction.response.send_message(f"Role selected: {self.values[0].mention} ✨", ephemeral=True)


class ImportantRolesView(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.selected_member_id = None
        self.selected_role_id = None
        self.add_item(MemberPicker())
        self.add_item(RolePicker())

    async def interaction_check(self, interaction):
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This roles panel belongs to another server.", ephemeral=True)
            return False
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message("🔐 Only this Discord server's owner can use Important Roles Studio.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Create 14 Roles", emoji="✨", style=discord.ButtonStyle.success, row=2)
    async def create_roles(self, interaction, button):
        guild = interaction.guild
        if interaction.user.id != guild.owner_id:
            return await interaction.response.send_message("Only the server owner can create these permission presets. 🔐", ephemeral=True)
        if not guild.me.guild_permissions.manage_roles:
            return await interaction.response.send_message("CUTIE needs Manage Roles permission first.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        created, reused, failed = [], [], []
        for name, permissions in ROLE_DEFINITIONS:
            existing = discord.utils.get(guild.roles, name=name)
            if existing:
                reused.append(name)
                continue
            try:
                await guild.create_role(
                    name=name,
                    permissions=permissions,
                    mentionable=False,
                    hoist=name in {"👑 Owner", "🏛️ Founder", "🤝 Co-Founder", "🛡️ Admin", "🔨 Head Moderator"},
                    reason=f"CUTIE Important Roles panel used by server owner {interaction.user}",
                )
                created.append(name)
            except discord.Forbidden:
                failed.append(f"{name} (permission / role hierarchy)")
            except discord.HTTPException:
                failed.append(f"{name} (Discord API error)")
        result = f"✨ Created: **{len(created)}**\n♻️ Already existed: **{len(reused)}**"
        if failed:
            result += "\n⚠️ Failed: " + ", ".join(failed)
        result += "\n🔇 Mute Role created with no global overwrite. Configure deny permissions in each intended channel."
        await animate_interaction_success(interaction, "14 Role Presets Processed! 🎀", result, 0xF4B8D7, "✨  ✧  🛡️  ✧  🎁")

    @discord.ui.button(label="Assign Selected Role", emoji="🎁", style=discord.ButtonStyle.primary, row=2)
    async def assign_role(self, interaction, button):
        if interaction.user.id != interaction.guild.owner_id:
            return await interaction.response.send_message("Only the server owner can assign roles from this panel. 🔐", ephemeral=True)
        if self.selected_member_id is None or self.selected_role_id is None:
            return await interaction.response.send_message("First select a member and a role from the menus above. 💗", ephemeral=True)
        role = interaction.guild.get_role(self.selected_role_id)
        if role is None or role.name not in ROLE_NAMES:
            return await interaction.response.send_message("Only existing CUTIE preset roles can be assigned here.", ephemeral=True)
        member = interaction.guild.get_member(self.selected_member_id)
        if member is None:
            try:
                member = await interaction.guild.fetch_member(self.selected_member_id)
            except discord.NotFound:
                return await interaction.response.send_message("That member is no longer in this server.", ephemeral=True)
            except discord.HTTPException:
                return await interaction.response.send_message("Could not fetch that member. Please retry.", ephemeral=True)
        if role >= interaction.guild.me.top_role:
            return await interaction.response.send_message("Move CUTIE's bot role above this role in Server Settings → Roles, then retry.", ephemeral=True)
        if member.id == interaction.guild.owner_id:
            return await interaction.response.send_message("The server owner already has full control; this panel won't modify the owner's roles.", ephemeral=True)
        if member.top_role >= interaction.guild.me.top_role:
            return await interaction.response.send_message("CUTIE cannot manage this member because their highest role is above or equal to the bot's role.", ephemeral=True)
        try:
            await member.add_roles(role, reason=f"CUTIE Important Roles panel used by server owner {interaction.user}")
            await animate_interaction_success(interaction, "Role Assigned Successfully! 🎁", f"{role.mention} has been assigned to {member.mention}.", 0xBFE8D0, "🎁  ✧  🛡️  ✧  💗")
        except discord.Forbidden:
            await interaction.response.send_message("Discord blocked the role change. Check Manage Roles and role hierarchy.", ephemeral=True)
        except discord.HTTPException:
            await interaction.response.send_message("Discord API error while assigning the role. Please retry.", ephemeral=True)


@app_commands.guild_only()
async def imp_roles_command(interaction):
    if interaction.user.id != interaction.guild.owner_id:
        return await interaction.response.send_message("🔐 Only the Discord server owner can open this permission preset panel.", ephemeral=True)
    await interaction.response.send_message(embed=role_embed(), view=ImportantRolesView(interaction.guild_id), ephemeral=True)


def register_command(bot):
    group = app_commands.Group(name="imp", description="Important server roles panel")
    group.add_command(app_commands.Command(name="roles", description="Create and assign CUTIE's 14 important role presets", callback=imp_roles_command))
    import cutie_audit_logs
    group.add_command(app_commands.Command(name="logs", description="Create and configure CUTIE's six private security log channels", callback=cutie_audit_logs.imp_logs_command))
    bot.tree.add_command(group)
