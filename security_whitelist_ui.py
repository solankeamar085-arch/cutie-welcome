"""Discord UI for managing CUTIE's category-scoped security whitelist."""
from __future__ import annotations

import asyncio
import logging

import discord
from success_messages import animate_interaction_success
from security_whitelist import (
    add_whitelist_entry, list_whitelist_entries, remove_whitelist_entry,
    validate_category,
)
from security_antinuke import WHITELIST_CATEGORIES
from security_staff import staff_permission_allowed

log = logging.getLogger("cutie.security.whitelist.ui")
CATEGORY_LABELS = {
    "antinuke": "AntiNuke", "automod": "Automod", "moderation": "Moderation",
    "antiraid": "AntiRaid", "antispam": "AntiSpam", "link_filter": "Link Filter",
    "everyone_here": "Everyone / Here Mention",
}


class WhitelistTargetPicker(discord.ui.View):
    """Native Discord member/role picker; never asks staff to paste IDs."""

    def __init__(self, parent: "WhitelistPanel", operation: str, target_type: str):
        super().__init__(timeout=180)
        self.guild_id = parent.guild_id
        self.user_id = parent.user_id
        self.category = parent.category
        self.operation = operation
        self.target_type = target_type
        if target_type == "role":
            selector = discord.ui.RoleSelect(placeholder="Select a server role", min_values=1, max_values=1, row=0)
        else:
            selector = discord.ui.UserSelect(placeholder="Select a server member", min_values=1, max_values=1, row=0)
        selector.callback = self.on_target_selected
        self.add_item(selector)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None or interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This whitelist picker belongs to another server.", ephemeral=True)
            return False
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("Only the staff member who opened this whitelist panel can submit its changes.", ephemeral=True)
            return False
        allowed = await staff_permission_allowed(
            self.guild_id, interaction.user.id, interaction.guild.owner_id,
            {role.id for role in getattr(interaction.user, "roles", [])}, "whitelist.manage",
        )
        if not allowed:
            await interaction.response.send_message("Your CUTIE staff profile doesn't allow whitelist configuration.", ephemeral=True)
            return False
        return True

    async def on_target_selected(self, interaction: discord.Interaction):
        selected = getattr(self.children[0], "values", [])
        if not selected:
            return await interaction.response.send_message("Select a valid server target first.", ephemeral=True)
        target = selected[0]
        guild = interaction.guild
        target_id = getattr(target, "id", None)
        if type(target_id) is not int or target_id <= 0:
            return await interaction.response.send_message("Discord returned an invalid target. No changes were made.", ephemeral=True)
        if self.target_type == "member":
            try:
                member = guild.get_member(target_id) or await guild.fetch_member(target_id)
            except discord.NotFound:
                return await interaction.response.send_message("That member is no longer in this server. No changes were made.", ephemeral=True)
            except discord.HTTPException:
                return await interaction.response.send_message("Discord couldn't verify that member right now. Try again.", ephemeral=True)
            target_id = member.id
        elif not isinstance(target, discord.Role) or target.guild.id != guild.id:
            return await interaction.response.send_message("Select a role from this server. No changes were made.", ephemeral=True)

        try:
            if self.operation == "add":
                changed = await add_whitelist_entry(guild.id, self.category, self.target_type, target_id, interaction.user.id)
                result = "Added to whitelist" if changed else "Already whitelisted (no duplicate created)"
            else:
                changed = await remove_whitelist_entry(guild.id, self.category, self.target_type, target_id, interaction.user.id)
                result = "Removed from whitelist" if changed else "No matching whitelist entry found"
            label = CATEGORY_LABELS[self.category]
            name = getattr(target, "display_name", getattr(target, "name", str(target_id)))
            if changed:
                status = "Added" if self.operation == "add" else "Removed"
                embed = discord.Embed(
                    title="CUTIE • Whitelist Success",
                    description=f"**{label}**\n{result}\nTarget: {name}",
                    color=discord.Color(0xF4B8D7),
                )
                embed.set_footer(text="CUTIE Security • Saved successfully 💗")
                embed = discord.Embed(
                    title="CUTIE • Whitelist Success",
                    description=f"**{label}**\n{result}\nTarget: {name}",
                    color=discord.Color(0xF4B8D7),
                )
                embed.set_footer(text="CUTIE Security • Saved successfully 💗")
                await interaction.response.send_message(embed=embed, ephemeral=True)
                # Animate only when the database confirms a real mutation.
                for frame in ("💗 ✨ 💗", "✨ 💗 ✨", "💗 ✨ 💗"):
                    await asyncio.sleep(0.22)
                    embed.set_footer(text=f"CUTIE Security • {status} successfully {frame}")
                    await interaction.edit_original_response(embed=embed)
            else:
                # No-op outcomes are informative, not successful mutations.
                embed = discord.Embed(
                    title="CUTIE • Whitelist Unchanged",
                    description=f"**{label}**\n{result}\nTarget: {name}",
                    color=discord.Color(0x9B9B9B),
                )
                embed.set_footer(text="CUTIE Security • No changes were made")
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception:
            log.exception("Whitelist UI operation failed")
            if not interaction.response.is_done():
                await interaction.response.send_message("Whitelist operation failed safely. Check host logs; no success was reported.", ephemeral=True)


class WhitelistPanel(discord.ui.View):
    def __init__(self, guild_id: int, user_id: int, category: str = "antinuke"):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.user_id = user_id
        self.category = category if category in CATEGORY_LABELS else "antinuke"
        options = [discord.SelectOption(label=CATEGORY_LABELS[key], value=key, default=(key == self.category)) for key in sorted(CATEGORY_LABELS)]
        self.category_select = discord.ui.Select(placeholder="Choose whitelist category", options=options, row=0)
        self.category_select.callback = self.select_category
        self.add_item(self.category_select)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This whitelist panel belongs to another server.", ephemeral=True)
            return False
        if interaction.user.id != self.user_id and not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is required.", ephemeral=True)
            return False
        allowed = await staff_permission_allowed(
            self.guild_id, interaction.user.id, interaction.guild.owner_id,
            {role.id for role in getattr(interaction.user, "roles", [])}, "whitelist.manage",
        )
        if not allowed:
            await interaction.response.send_message("Your CUTIE staff profile doesn't allow whitelist configuration.", ephemeral=True)
            return False
        return True

    async def select_category(self, interaction: discord.Interaction):
        self.category = self.category_select.values[0]
        await interaction.response.edit_message(content=f"Selected category: **{CATEGORY_LABELS[self.category]}**. Add, remove, or view entries below.", view=self)

    @discord.ui.button(label="Add Member", emoji="➕", style=discord.ButtonStyle.success, row=1)
    async def add_member(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Select the member to whitelist.", view=WhitelistTargetPicker(self, "add", "member"), ephemeral=True)

    @discord.ui.button(label="Add Role", emoji="🛡️", style=discord.ButtonStyle.success, row=1)
    async def add_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Select the role to whitelist.", view=WhitelistTargetPicker(self, "add", "role"), ephemeral=True)

    @discord.ui.button(label="Remove Member", emoji="➖", style=discord.ButtonStyle.danger, row=2)
    async def remove_member(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Select the member to remove from whitelist.", view=WhitelistTargetPicker(self, "remove", "member"), ephemeral=True)

    @discord.ui.button(label="Remove Role", emoji="🛡️", style=discord.ButtonStyle.danger, row=2)
    async def remove_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Select the role to remove from whitelist.", view=WhitelistTargetPicker(self, "remove", "role"), ephemeral=True)

    @discord.ui.button(label="View Entries", emoji="📋", style=discord.ButtonStyle.primary, row=3)
    async def view_entries(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            entries = await list_whitelist_entries(self.guild_id, self.category)
        except Exception:
            log.exception("Whitelist entries load failed for guild=%s category=%s", self.guild_id, self.category)
            return await interaction.response.send_message(
                "Whitelist entries couldn't be loaded due to a database error. Check host logs; no changes were made.",
                ephemeral=True,
            )
        label = CATEGORY_LABELS[self.category]
        if not entries:
            return await interaction.response.send_message(f"**{label}** whitelist is empty.", ephemeral=True)

        # Discord message content is capped at 2,000 characters. Keep a margin
        # for the title and truncation notice rather than attempting huge output.
        lines = []
        for item in entries:
            target = f"<@{item['target_id']}>" if item["target_type"] == "member" else f"<@&{item['target_id']}>"
            line = f"• {item['target_type'].title()}: {target} — added by <@{item['added_by']}> ({item['added_at']})"
            if sum(len(part) for part in lines) + len(lines) + len(line) + 120 > 1800:
                break
            lines.append(line)
        shown = len(lines)
        suffix = f"\n…showing {shown} of {len(entries)} entries." if shown < len(entries) else ""
        content = f"**{label} Whitelist**\n" + "\n".join(lines) + suffix
        await interaction.response.send_message(content, ephemeral=True)
