import discord

from database import get_settings, save_settings

class WelcomeMessageModal(discord.ui.Modal, title="Edit welcome message"):
    message = discord.ui.TextInput(
        label="Welcome message",
        style=discord.TextStyle.paragraph,
        max_length=1000,
        placeholder="Use {user}, {server}, and {count}",
    )
    footer = discord.ui.TextInput(
        label="Card footer", max_length=200, required=False
    )

    def __init__(self, guild_id: int, current: dict):
        super().__init__()
        self.guild_id = guild_id
        self.message.default = current["message"]
        self.footer.default = current["footer"] or ""

    async def on_submit(self, interaction: discord.Interaction):
        settings = await get_settings(self.guild_id)
        settings["message"] = str(self.message.value)
        settings["footer"] = str(self.footer.value)
        await save_settings(self.guild_id, settings)
        await interaction.response.send_message(
            "Welcome text and footer saved 🎀", ephemeral=True
        )

class ColorModal(discord.ui.Modal, title="Change card color"):
    hex_color = discord.ui.TextInput(
        label="HEX color (example: #F4A7C7)", max_length=7
    )

    def __init__(self, guild_id: int, current: dict):
        super().__init__()
        self.guild_id = guild_id
        self.hex_color.default = f"#{current['color']:06X}"

    async def on_submit(self, interaction: discord.Interaction):
        raw = str(self.hex_color.value).strip().lstrip("#")
        try:
            if len(raw) != 6:
                raise ValueError
            color = int(raw, 16)
        except ValueError:
            await interaction.response.send_message(
                "Please enter a valid 6-digit HEX color, e.g. #F4A7C7.",
                ephemeral=True,
            )
            return
        settings = await get_settings(self.guild_id)
        settings["color"] = color
        await save_settings(self.guild_id, settings)
        await interaction.response.send_message("Card color saved 🎨", ephemeral=True)

class WelcomePanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message(
                "This panel belongs to another server.", ephemeral=True
            )
            return False
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "Only members with Manage Server permission can use this panel.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Welcome ON/OFF", style=discord.ButtonStyle.success, row=0)
    async def toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        settings["enabled"] = 0 if settings["enabled"] else 1
        await save_settings(self.guild_id, settings)
        await interaction.response.send_message(
            f"Welcome system is now {'ON' if settings['enabled'] else 'OFF'}.",
            ephemeral=True,
        )

    @discord.ui.button(label="Set welcome channel", style=discord.ButtonStyle.primary, row=0)
    async def channel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "Choose the welcome channel below:",
            view=ChannelPicker(self.guild_id), ephemeral=True,
        )

    @discord.ui.button(label="Edit message/footer", style=discord.ButtonStyle.secondary, row=1)
    async def edit_message(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(
            WelcomeMessageModal(self.guild_id, await get_settings(self.guild_id))
        )

    @discord.ui.button(label="Change card color", style=discord.ButtonStyle.secondary, row=1)
    async def edit_color(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(
            ColorModal(self.guild_id, await get_settings(self.guild_id))
        )

    @discord.ui.button(label="Goodbye ON/OFF", style=discord.ButtonStyle.secondary, row=2)
    async def toggle_goodbye(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        settings["goodbye_enabled"] = 0 if settings["goodbye_enabled"] else 1
        if settings["goodbye_enabled"] and not settings["goodbye_channel_id"]:
            settings["goodbye_channel_id"] = settings["channel_id"]
        await save_settings(self.guild_id, settings)
        await interaction.response.send_message(
            f"Goodbye messages {'enabled' if settings['goodbye_enabled'] else 'disabled'}.",
            ephemeral=True,
        )

class ChannelPicker(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        self.add_item(ChannelSelect(guild_id))

class ChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, guild_id: int):
        super().__init__(
            channel_types=[discord.ChannelType.text],
            placeholder="Select welcome channel",
        )
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id:
            return await interaction.response.send_message(
                "This picker belongs to another server.", ephemeral=True
            )
        if not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message(
                "Manage Server permission is required.", ephemeral=True
            )
        settings = await get_settings(self.guild_id)
        selected_channel = self.values[0]
        settings["channel_id"] = selected_channel.id
        if not settings["goodbye_channel_id"]:
            settings["goodbye_channel_id"] = selected_channel.id
        await save_settings(self.guild_id, settings)
        await interaction.response.send_message(
            f"Welcome channel set to {selected_channel.mention}.", ephemeral=True
        )
