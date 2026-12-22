import discord

from database import get_settings, save_settings
from welcome import build_welcome


def setup_embed(guild: discord.Guild, settings: dict) -> discord.Embed:
    """Build the private CUTIE control-panel summary for one guild."""
    welcome_channel = guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
    goodbye_channel = guild.get_channel(settings["goodbye_channel_id"]) if settings["goodbye_channel_id"] else None

    embed = discord.Embed(
        title="🎀 CUTIE • Welcome Control Panel",
        description=(
            "Personalize your server's welcome card and goodbye messages.\n"
            "Changes are saved automatically and apply only to this server."
        ),
        color=discord.Color(settings["color"]),
    )
    embed.add_field(name="Welcome system", value="🟢 Enabled" if settings["enabled"] else "🔴 Disabled", inline=True)
    embed.add_field(name="Welcome channel", value=welcome_channel.mention if welcome_channel else "Not configured", inline=True)
    embed.add_field(name="Card image", value="🖼️ Custom upload" if settings["image_path"] else "✨ Default server/member artwork", inline=True)
    embed.add_field(name="Goodbye messages", value="🟢 Enabled" if settings["goodbye_enabled"] else "🔴 Disabled", inline=True)
    embed.add_field(name="Goodbye channel", value=goodbye_channel.mention if goodbye_channel else "Same as welcome / not set", inline=True)
    preview = settings["message"]
    if len(preview) > 180:
        preview = preview[:177] + "..."
    embed.add_field(name="Card title", value=settings.get("title") or "No title configured", inline=False)\n    embed.add_field(name="Welcome text preview", value=preview or "No message configured", inline=False)
    embed.add_field(
        name="Available placeholders",
        value="`{user}` mention • `{username}` display name • `{server}` server name • `{count}` count • `{member_id}` ID • `{joined_at}` join time • `{created_at}` account creation • `{server_created}` server creation",
        inline=False,
    )
    embed.add_field(name="Image tools", value="Upload with `/welcome_image` • Remove with `/welcome_image_remove`", inline=False)
    embed.set_footer(text="Only server managers can use this private panel • CUTIE 🎀")
    return embed


class WelcomeMessageModal(discord.ui.Modal, title="Customize welcome card"):
    title_text = discord.ui.TextInput(label="Card title", max_length=256, placeholder="A new star just joined! ✨")
    message = discord.ui.TextInput(
        label="Welcome message",
        style=discord.TextStyle.paragraph,
        max_length=1000,
        placeholder="Welcome {user} to {server}! You are member #{count} 🎀",
    )
    footer = discord.ui.TextInput(
        label="Card footer (optional)", max_length=200, required=False
    )

    def __init__(self, guild_id: int, current: dict):
        super().__init__()
        self.guild_id = guild_id
        self.title_text.default = current.get("title", "A new star just joined! ✨")
        self.message.default = current["message"]
        self.footer.default = current["footer"] or ""

    async def on_submit(self, interaction: discord.Interaction):
        settings = await get_settings(self.guild_id)
        settings["title"] = str(self.title_text.value).strip() or "A new star just joined! ✨"\n        settings["message"] = str(self.message.value).strip()
        settings["footer"] = str(self.footer.value).strip()
        await save_settings(self.guild_id, settings)
        await interaction.response.send_message("Welcome message and footer saved 🎀", ephemeral=True)


class ColorModal(discord.ui.Modal, title="Customize welcome card color"):
    hex_color = discord.ui.TextInput(
        label="HEX color (example: #F4A7C7)", max_length=7, min_length=6
    )

    def __init__(self, guild_id: int, current: dict):
        super().__init__()
        self.guild_id = guild_id
        self.hex_color.default = f"#{current['color']:06X}"

    async def on_submit(self, interaction: discord.Interaction):
        raw = str(self.hex_color.value).strip().lstrip("#")
        try:
            if len(raw) != 6 or any(char not in "0123456789abcdefABCDEF" for char in raw):
                raise ValueError
            color = int(raw, 16)
        except ValueError:
            await interaction.response.send_message(
                "Enter a valid 6-digit HEX color, for example #F4A7C7.", ephemeral=True
            )
            return
        settings = await get_settings(self.guild_id)
        settings["color"] = color
        await save_settings(self.guild_id, settings)
        await interaction.response.send_message("Card color saved 🎨", ephemeral=True)


class WelcomePanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This panel belongs to another server.", ephemeral=True)
            return False
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "Manage Server permission is required to configure CUTIE.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Welcome ON/OFF", emoji="🎀", style=discord.ButtonStyle.success, row=0)
    async def toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        settings["enabled"] = 0 if settings["enabled"] else 1
        await save_settings(self.guild_id, settings)
        await interaction.response.edit_message(embed=setup_embed(interaction.guild, settings), view=self)

    @discord.ui.button(label="Welcome channel", emoji="📍", style=discord.ButtonStyle.primary, row=0)
    async def channel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "Select the text channel where new members should be welcomed:",
            view=ChannelPicker(self.guild_id, "welcome"), ephemeral=True,
        )

    @discord.ui.button(label="Edit text & footer", emoji="✏️", style=discord.ButtonStyle.secondary, row=1)
    async def edit_message(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(WelcomeMessageModal(self.guild_id, await get_settings(self.guild_id)))

    @discord.ui.button(label="Card color", emoji="🎨", style=discord.ButtonStyle.secondary, row=1)
    async def edit_color(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ColorModal(self.guild_id, await get_settings(self.guild_id)))

    @discord.ui.button(label="Goodbye ON/OFF", emoji="👋", style=discord.ButtonStyle.secondary, row=2)
    async def toggle_goodbye(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        settings["goodbye_enabled"] = 0 if settings["goodbye_enabled"] else 1
        if settings["goodbye_enabled"] and not settings["goodbye_channel_id"]:
            settings["goodbye_channel_id"] = settings["channel_id"]
        await save_settings(self.guild_id, settings)
        await interaction.response.edit_message(embed=setup_embed(interaction.guild, settings), view=self)

    @discord.ui.button(label="Goodbye channel", emoji="📨", style=discord.ButtonStyle.secondary, row=2)
    async def goodbye_channel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "Select the channel for leave messages:",
            view=ChannelPicker(self.guild_id, "goodbye"), ephemeral=True,
        )

    @discord.ui.button(label="Send test card", emoji="💌", style=discord.ButtonStyle.primary, row=3)
    async def test_card(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        channel = interaction.guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("Choose a welcome channel first.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        embed, image_file, _ = await build_welcome(interaction.user)
        try:
            await channel.send(
                embed=embed,
                file=image_file,
                allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
            )
        finally:
            if image_file:
                image_file.close()
        await interaction.followup.send("Test welcome card sent to your configured channel 🎀", ephemeral=True)

    @discord.ui.button(label="Refresh panel", emoji="🔄", style=discord.ButtonStyle.secondary, row=3)
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        await interaction.response.edit_message(embed=setup_embed(interaction.guild, settings), view=self)


class ChannelPicker(discord.ui.View):
    def __init__(self, guild_id: int, target: str):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        self.target = target
        self.add_item(ChannelSelect(guild_id, target))


class ChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, guild_id: int, target: str):
        super().__init__(
            channel_types=[discord.ChannelType.text],
            placeholder="Choose a text channel",
        )
        self.guild_id = guild_id
        self.target = target

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("This picker belongs to another server.", ephemeral=True)
        if not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Manage Server permission is required.", ephemeral=True)

        settings = await get_settings(self.guild_id)
        selected_channel = self.values[0]
        if self.target == "goodbye":
            settings["goodbye_channel_id"] = selected_channel.id
            label = "Goodbye"
        else:
            settings["channel_id"] = selected_channel.id
            if not settings["goodbye_channel_id"]:
                settings["goodbye_channel_id"] = selected_channel.id
            label = "Welcome"
        await save_settings(self.guild_id, settings)
        await interaction.response.send_message(
            f"{label} channel set to {selected_channel.mention}. Use Refresh panel to see the updated settings.", ephemeral=True
        )
