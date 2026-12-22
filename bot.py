import logging

import discord
from discord import app_commands
from discord.ext import commands

from config import ALLOWED_IMAGE_EXTENSIONS, IMAGE_DIR, MAX_IMAGE_BYTES, TOKEN
from database import get_settings, init_db, save_settings
from panel import HomePanel, home_embed, ColorStudioPanel

from welcome import build_welcome, format_message
from uploads import consume_banner_upload, upload_is_pending

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("cutie")

intents = discord.Intents.default()
intents.members = True  # Enable Server Members Intent in the Developer Portal.

class CutieBot(commands.Bot):
    async def setup_hook(self):
        await init_db()
        synced = await self.tree.sync()
        log.info("Synced %d application commands.", len(synced))

bot = CutieBot(command_prefix="!", intents=intents)

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return
    if not upload_is_pending(message.guild.id, message.author.id):
        await bot.process_commands(message)
        return
    if not message.attachments:
        return
    attachment = message.attachments[0]
    extension = "." + attachment.filename.rsplit(".", 1)[-1].lower() if "." in attachment.filename else ""
    if extension not in ALLOWED_IMAGE_EXTENSIONS or not (attachment.content_type or "").startswith("image/"):
        await message.reply("Please attach a PNG, JPG, JPEG, WEBP or GIF image file 🖼️", mention_author=False)
        return
    if attachment.size > MAX_IMAGE_BYTES:
        await message.reply("Image must be 8 MB or smaller 💗", mention_author=False)
        return
    if not message.author.guild_permissions.manage_guild:
        return
    try:
        IMAGE_DIR.mkdir(parents=True, exist_ok=True)
        path = IMAGE_DIR / f"{message.guild.id}{extension}"
        await attachment.save(path)
        settings = await get_settings(message.guild.id)
        settings["image_path"] = str(path)
        await save_settings(message.guild.id, settings)
        await message.reply("Banner uploaded and saved beautifully 🎀 Open /setup → Banner Studio → Refresh to see it.", mention_author=False)
        await consume_banner_upload(message.guild.id, message.author.id)
    except Exception:
        log.exception("Panel banner upload failed for guild %s", message.guild.id)
        await message.reply("Could not save banner. Check host storage/logs or Open /setup → Banner Studio and try again.", mention_author=False)

@bot.event
async def on_ready():
    log.info("CUTIE is online as %s (ID: %s)", bot.user, bot.user.id if bot.user else "?")

@bot.event
async def on_member_join(member: discord.Member):
    try:
        embed, image_file, settings = await build_welcome(member)
        if not settings["enabled"] or not settings["channel_id"]:
            if image_file:
                image_file.close()
            return
        channel = member.guild.get_channel(settings["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            if image_file:
                image_file.close()
            log.warning("Welcome channel is missing or is not a text channel for guild %s", member.guild.id)
            return
        try:
            await channel.send(
                embed=embed,
                file=image_file,
                allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
            )
        finally:
            if image_file:
                image_file.close()
    except Exception:
        log.exception("Failed to send welcome message in guild %s", member.guild.id)

@bot.event
async def on_member_remove(member: discord.Member):
    try:
        settings = await get_settings(member.guild.id)
        if not settings["goodbye_enabled"]:
            return
        channel_id = settings.get("goodbye_channel_id") or settings.get("channel_id")
        channel = member.guild.get_channel(channel_id) if channel_id else None
        if not isinstance(channel, discord.TextChannel):
            return
        embed = discord.Embed(
            title=settings.get("goodbye_title") or "A member said goodbye 👋",
            description=format_message(settings.get("goodbye_message") or "We will miss you, {user}! Take care 💗", member),
            color=discord.Color(settings.get("goodbye_color", settings["color"])),
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        if settings.get("goodbye_footer"):
            embed.set_footer(text=format_message(settings["goodbye_footer"], member))
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        log.exception("Failed to send goodbye message in guild %s", member.guild.id)

hex_group = app_commands.Group(name="hex", description="CUTIE welcome and goodbye card color controls")

@hex_group.command(name="set", description="Open the private color palette for welcome/goodbye cards")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def hex_set(interaction: discord.Interaction):
    embed = discord.Embed(
        title="🎨 CUTIE • Color Studio",
        description="Choose Welcome or Goodbye card from the menu, then pick a preset or Custom HEX. Changes save automatically 💗",
        color=discord.Color(0xECA9D2),
    )
    await interaction.response.send_message(embed=embed, view=ColorStudioPanel(interaction.guild_id), ephemeral=True)

bot.tree.add_command(hex_group)

@bot.tree.command(name="setup", description="Open CUTIE server setup control panel")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def setup_panel(interaction: discord.Interaction):
    settings = await get_settings(interaction.guild_id)
    await interaction.response.send_message(
        embed=home_embed(interaction.guild, settings),
        view=HomePanel(interaction.guild_id),
        ephemeral=True,
    )

@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        message = "You need the Manage Server permission to configure CUTIE."
    elif isinstance(error, app_commands.NoPrivateMessage):
        message = "This command can only be used inside a Discord server."
    else:
        log.exception("Application command failed", exc_info=error)
        message = "Something went wrong. Please check the bot host logs."
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except discord.HTTPException:
        log.warning("Could not send command error response.")

if not TOKEN:
    raise RuntimeError(
        "DISCORD_TOKEN is missing. Set it in your hosting panel's environment variables "
        "or in a local .env file. Never put the token in GitHub."
    )

bot.run(TOKEN)
