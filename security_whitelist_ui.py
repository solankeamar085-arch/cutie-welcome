"""Discord UI for managing CUTIE's category-scoped security whitelist."""
from __future__ import annotations

import logging

import discord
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


class WhitelistTargetModal(discord.ui.Modal):
    def __init__(self, parent: "WhitelistPanel", operation: str):
        super().__init__(title=f"Whitelist • {operation.title()} target")
        self.parent_panel = parent
        self.operation = operation
        # Snapshot the panel identity/category: a modal may outlive its view.
        self.guild_id = parent.guild_id
        self.user_id = parent.user_id
        self.category = parent.category
        self.target_id = discord.ui.TextInput(
            label="Member or Role Discord ID", placeholder="Paste numeric ID", min_length=17,
            max_length=20, required=True,
        )
        self.add_item(self.target_id)

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.guild is None or interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("This whitelist modal belongs to another server.", ephemeral=True)
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message("Only the staff member who opened this whitelist panel can submit its changes.", ephemeral=True)
        raw = str(self.target_id.value).strip()
        if not raw.isdigit() or int(raw) <= 0:
            return await interaction.response.send_message("Enter a valid positive Discord ID.", ephemeral=True)
        target_id = int(raw)
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Use this inside a server.", ephemeral=True)
        allowed = await staff_permission_allowed(
            guild.id, interaction.user.id, guild.owner_id,
            {role.id for role in getattr(interaction.user, "roles", [])}, "whitelist.manage",
        )
        if not allowed:
            return await interaction.response.send_message("Your CUTIE staff profile doesn't allow whitelist configuration.", ephemeral=True)
        target_type = "role" if guild.get_role(target_id) else None
        if target_type is None:
            try:
                await guild.fetch_member(target_id)
                target_type = "member"
            except discord.NotFound:
                target_type = None
            except discord.HTTPException:
                return await interaction.response.send_message("Discord couldn't verify that member ID right now. Try again.", ephemeral=True)
        if target_type is None:
            return await interaction.response.send_message("That ID isn't a member or role in this server. Check the ID and try again.", ephemeral=True)
        try:
            if self.operation == "add":
                changed = await add_whitelist_entry(guild.id, self.category, target_type, target_id, interaction.user.id)
                result = "Added to whitelist" if changed else "Already whitelisted (no duplicate created)"
            else:
                changed = await remove_whitelist_entry(guild.id, self.category, target_type, target_id, interaction.user.id)
                result = "Removed from whitelist" if changed else "No matching whitelist entry found"
            await interaction.response.send_message(f"**{CATEGORY_LABELS[self.category]}** • {result} 💗", ephemeral=True)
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

    @discord.ui.button(label="Add Member / Role", emoji="➕", style=discord.ButtonStyle.success, row=1)
    async def add_entry(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(WhitelistTargetModal(self, "add"))

    @discord.ui.button(label="Remove Member / Role", emoji="➖", style=discord.ButtonStyle.danger, row=1)
    async def remove_entry(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(WhitelistTargetModal(self, "remove"))

    @discord.ui.button(label="View Entries", emoji="📋", style=discord.ButtonStyle.primary, row=2)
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
        suffix = f"\\n…showing {shown} of {len(entries)} entries." if shown < len(entries) else ""
        content = f"**{label} Whitelist**\\n" + "\\n".join(lines) + suffix
        await interaction.response.send_message(content, ephemeral=True)
