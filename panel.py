import discord
from pathlib import Path

from database import get_settings, save_settings
from welcome import build_welcome


def setup_embed(guild: discord.Guild, settings: dict) -> discord.Embed:
    """Build a compact, cute private CUTIE welcome settings panel."""
    welcome_channel = guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
    goodbye_channel = guild.get_channel(settings["goodbye_channel_id"]) if settings["goodbye_channel_id"] else None

    embed = discord.Embed(
        title="🎀 CUTIE • Welcome Setup",
        description="Make your server feel like home ✨\n*Settings save automatically.*",
        color=discord.Color(settings["color"]),
    )
    embed.add_field(
        name="🌷 Welcome",
        value=f'{"🟢 ON" if settings["enabled"] else "⚪ OFF"}  •  {welcome_channel.mention if welcome_channel else "Choose a channel"}',
        inline=False,
    )
    embed.add_field(
        name="🖼️ Card banner",
        value="Custom banner set" if settings["image_path"] else "Member avatar only",
        inline=True,
    )
    embed.add_field(
        name="👋 Goodbye",
        value=f'{"🟢 ON" if settings["goodbye_enabled"] else "⚪ OFF"}  •  {goodbye_channel.mention if goodbye_channel else "Not set"}',
        inline=True,
    )
    title = settings.get("title") or "Welcome!"
    if len(title) > 80:
        title = title[:77] + "..."
    preview = settings.get("message") or "No message yet"
    if len(preview) > 150:
        preview = preview[:147] + "..."
    embed.add_field(name="💌 Card text", value=f"**{discord.utils.escape_markdown(title)}**\n{discord.utils.escape_markdown(preview)}", inline=False)
    embed.add_field(
        name="🏷️ Tags for each card",
        value=(
            "**🌷 WELCOME tags**\\n"
            "`{user}` `{mention}` · `{username}` `{display_name}` `{member}` · `{member_id}` · `{joined_at}`\\n"
            "`{server}` `{server_name}` · `{count}` `{member_count}` · `{created_at}` `{account_created}` `{server_created}`\\n\\n"
            "**👋 GOODBYE tags**\\n"
            "Member: `{user}` `{mention}` `{username}` `{display_name}` `{member}` `{member_id}`\\n"
            "Server: `{server}` `{server_name}` `{count}` `{member_count}`\\n"
            "Dates: `{joined_at}` `{created_at}` `{account_created}` `{server_created}`\\n\\n"
            "**🖼️ BANNER**\\n"
            "Banner is an image setting, not a text card—welcome tags apply to the welcome message shown over the banner card.\\n"
            "*Tag meanings: names/mentions, IDs, member count, join & creation dates. Copy exact tags into card text 💗*"
        ),
        inline=False,
    )
    embed.set_footer(text="Admin controls • CUTIE ♡")
    return embed


class WelcomeMessageModal(discord.ui.Modal, title="💌 Edit welcome card"):
    title_text = discord.ui.TextInput(label="Short card title", max_length=256, placeholder="A new star joined! ✨")
    message = discord.ui.TextInput(label="Welcome message", style=discord.TextStyle.paragraph, max_length=1000,
                                   placeholder="Welcome {user} to {server}! Member #{count} 🎀")
    footer = discord.ui.TextInput(label="Tiny footer (optional)", max_length=200, required=False)

    def __init__(self, guild_id: int, current: dict):
        super().__init__()
        self.guild_id = guild_id
        self.title_text.default = current.get("title", "A new star just joined! ✨")
        self.message.default = current["message"]
        self.footer.default = current["footer"] or ""

    async def on_submit(self, interaction: discord.Interaction):
        settings = await get_settings(self.guild_id)
        settings["title"] = str(self.title_text.value).strip() or "Welcome! ✨"
        settings["message"] = str(self.message.value).strip()
        settings["footer"] = str(self.footer.value).strip()
        await save_settings(self.guild_id, settings)
        await interaction.response.send_message("Yay! Welcome card updated 💗", ephemeral=True)


class ColorModal(discord.ui.Modal, title="🎨 Card color"):
    hex_color = discord.ui.TextInput(label="HEX color (example: #F4A7C7)", max_length=7, min_length=6)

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
            await interaction.response.send_message("Please use a valid HEX color, like #F4A7C7 🎨", ephemeral=True)
            return
        settings = await get_settings(self.guild_id)
        settings["color"] = color
        await save_settings(self.guild_id, settings)
        await interaction.response.send_message("Pretty color saved! 🎨", ephemeral=True)


class WelcomePanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This panel belongs to another server 💗", ephemeral=True)
            return False
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("You need Manage Server permission to change Cutie's settings.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Welcome ON / OFF", emoji="🎀", style=discord.ButtonStyle.success, row=0)
    async def toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        settings["enabled"] = 0 if settings["enabled"] else 1
        await save_settings(self.guild_id, settings)
        latest = await get_settings(self.guild_id)
        await interaction.response.edit_message(embed=setup_embed(interaction.guild, latest), view=self)

    @discord.ui.button(label="Welcome channel", emoji="📍", style=discord.ButtonStyle.primary, row=0)
    async def channel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Pick where your welcome hugs should appear 🌷",
                                                view=ChannelPicker(self.guild_id, "welcome"), ephemeral=True)

    @discord.ui.button(label="Edit card text", emoji="✏️", style=discord.ButtonStyle.secondary, row=1)
    async def edit_message(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(WelcomeMessageModal(self.guild_id, await get_settings(self.guild_id)))

    @discord.ui.button(label="Card color", emoji="🎨", style=discord.ButtonStyle.secondary, row=1)
    async def edit_color(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ColorModal(self.guild_id, await get_settings(self.guild_id)))

    @discord.ui.button(label="Goodbye ON / OFF", emoji="👋", style=discord.ButtonStyle.secondary, row=2)
    async def toggle_goodbye(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        settings["goodbye_enabled"] = 0 if settings["goodbye_enabled"] else 1
        if settings["goodbye_enabled"] and not settings["goodbye_channel_id"]:
            settings["goodbye_channel_id"] = settings["channel_id"]
        await save_settings(self.guild_id, settings)
        latest = await get_settings(self.guild_id)
        await interaction.response.edit_message(embed=setup_embed(interaction.guild, latest), view=self)

    @discord.ui.button(label="Goodbye channel", emoji="📨", style=discord.ButtonStyle.secondary, row=2)
    async def goodbye_channel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Pick where goodbye messages should appear 💌",
                                                view=ChannelPicker(self.guild_id, "goodbye"), ephemeral=True)

    @discord.ui.button(label="Banner upload", emoji="🖼️", style=discord.ButtonStyle.primary, row=4)
    async def banner_upload(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = discord.Embed(
            title="🖼️ Welcome banner",
            description=("Add a custom image to make your welcome card extra cute! 💗\n\n"
                        "**Upload:** run `/welcome_image` and attach a PNG, JPG, JPEG, WEBP, or GIF (max 8 MB).\n"
                        "**Remove:** tap the `Remove banner` button below.\n\n"
                        "Image links aren't accepted; upload the actual image file."),
            color=discord.Color(0xF4A7C7),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Remove banner", emoji="🧹", style=discord.ButtonStyle.secondary, row=4)
    async def banner_remove(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        saved_path = settings.get("image_path")
        if saved_path:
            try:
                Path(saved_path).unlink(missing_ok=True)
            except OSError:
                await interaction.response.send_message(
                    "Couldn't remove the banner file from hosting storage. Check host logs 💗",
                    ephemeral=True,
                )
                return
        settings["image_path"] = None
        await save_settings(self.guild_id, settings)
        latest = await get_settings(self.guild_id)
        await interaction.response.edit_message(embed=setup_embed(interaction.guild, latest), view=self)
        await interaction.followup.send("Banner removed! Cutie will use the member avatar again 🌷", ephemeral=True)

    @discord.ui.button(label="Test welcome", emoji="💗", style=discord.ButtonStyle.primary, row=3)
    async def test_card(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_settings(self.guild_id)
        channel = interaction.guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("Choose a welcome channel first 🌷", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        embed, image_file, _ = await build_welcome(interaction.user)
        try:
            await channel.send(embed=embed, file=image_file,
                               allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
        finally:
            if image_file:
                image_file.close()
        await interaction.followup.send("Test card sent! Hope you love it 💗", ephemeral=True)

    @discord.ui.button(label="Refresh", emoji="🔄", style=discord.ButtonStyle.secondary, row=3)
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        latest = await get_settings(self.guild_id)
        await interaction.response.edit_message(embed=setup_embed(interaction.guild, latest), view=self)


class ChannelPicker(discord.ui.View):
    def __init__(self, guild_id: int, target: str):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        self.target = target
        self.add_item(ChannelSelect(guild_id, target))


class ChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, guild_id: int, target: str):
        super().__init__(channel_types=[discord.ChannelType.text], placeholder="Choose a text channel 🌷")
        self.guild_id = guild_id
        self.target = target

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("This picker belongs to another server 💗", ephemeral=True)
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
        await interaction.response.send_message(f"{label} channel saved! {selected_channel.mention} 💗", ephemeral=True)
