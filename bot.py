import logging

import discord
from discord import app_commands
from discord.ext import commands

from config import ALLOWED_IMAGE_EXTENSIONS, IMAGE_DIR, MAX_IMAGE_BYTES, TOKEN
from database import get_settings, init_db, save_settings
from panel import WelcomePanel
from welcome import build_welcome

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
            description=f"**{discord.utils.escape_markdown(member.display_name)}** has left the server. We'll miss you 💗",
            color=discord.Color(settings["color"]),
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        if settings["footer"]:
            embed.set_footer(text=settings["footer"])
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        log.exception("Failed to send goodbye message in guild %s", member.guild.id)

@bot.tree.command(name="welcome", description="Open CUTIE welcome configuration panel")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def welcome_panel(interaction: discord.Interaction):
    settings = await get_settings(interaction.guild_id)
    channel = interaction.guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
    embed = discord.Embed(
        title="🎀 CUTIE Welcome Setup",
        description="Configure this server's welcome system. Every server has separate saved settings.",
        color=discord.Color(settings["color"]),
    )
    embed.add_field(name="Welcome", value="🟢 ON" if settings["enabled"] else "🔴 OFF", inline=True)
    embed.add_field(name="Channel", value=channel.mention if channel else "Not selected", inline=True)
    embed.add_field(name="Image", value="Uploaded" if settings["image_path"] else "No image", inline=True)
    embed.add_field(name="Placeholders", value="`{user}` • `{server}` • `{count}`", inline=False)
    embed.set_footer(text="Panel controls are visible only to you • CUTIE 🎀")
    await interaction.response.send_message(
        embed=embed, view=WelcomePanel(interaction.guild_id), ephemeral=True
    )

@bot.tree.command(name="welcome_image", description="Upload or replace the welcome card image")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.describe(image="Attach an image file here. Image links/URLs are not accepted.")
async def welcome_image(interaction: discord.Interaction, image: discord.Attachment):
    extension = "." + image.filename.rsplit(".", 1)[-1].lower() if "." in image.filename else ""
    if extension not in ALLOWED_IMAGE_EXTENSIONS or not (image.content_type or "").startswith("image/"):
        return await interaction.response.send_message(
            "Please attach a PNG, JPG, JPEG, WEBP, or GIF image file. URLs are not accepted.",
            ephemeral=True,
        )
    if image.size > MAX_IMAGE_BYTES:
        return await interaction.response.send_message(
            "Image must be 8 MB or smaller.", ephemeral=True
        )
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        IMAGE_DIR.mkdir(parents=True, exist_ok=True)
        path = IMAGE_DIR / f"{interaction.guild_id}{extension}"
        await image.save(path)
        settings = await get_settings(interaction.guild_id)
        settings["image_path"] = str(path)
        await save_settings(interaction.guild_id, settings)
        await interaction.followup.send(
            "Welcome card image uploaded and saved 🎀", ephemeral=True
        )
    except Exception:
        log.exception("Image upload failed for guild %s", interaction.guild_id)
        await interaction.followup.send(
            "Image upload failed. Check the host's writable storage and logs.", ephemeral=True
        )

@bot.tree.command(name="welcome_image_remove", description="Remove the uploaded welcome card image")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def welcome_image_remove(interaction: discord.Interaction):
    settings = await get_settings(interaction.guild_id)
    saved_path = settings.get("image_path")
    if saved_path:
        try:
            from pathlib import Path
            Path(saved_path).unlink(missing_ok=True)
        except OSError:
            log.warning("Could not delete welcome image file for guild %s", interaction.guild_id)
    settings["image_path"] = None
    await save_settings(interaction.guild_id, settings)
    await interaction.response.send_message(
        "Uploaded image removed. The card will use the member avatar instead.", ephemeral=True
    )

@bot.tree.command(name="welcome_test", description="Send a sample welcome card to your configured channel")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def welcome_test(interaction: discord.Interaction):
    settings = await get_settings(interaction.guild_id)
    channel = interaction.guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
    if not isinstance(channel, discord.TextChannel):
        return await interaction.response.send_message(
            "First choose a welcome channel in /welcome.", ephemeral=True
        )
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
    await interaction.response.send_message("Test welcome card sent 🎀", ephemeral=True)

@bot.tree.command(name="goodbye", description="Turn goodbye messages on or off")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def goodbye(interaction: discord.Interaction):
    settings = await get_settings(interaction.guild_id)
    settings["goodbye_enabled"] = 0 if settings["goodbye_enabled"] else 1
    if settings["goodbye_enabled"] and not settings["goodbye_channel_id"]:
        settings["goodbye_channel_id"] = settings["channel_id"]
    await save_settings(interaction.guild_id, settings)
    await interaction.response.send_message(
        f"Goodbye messages are now {'ON' if settings['goodbye_enabled'] else 'OFF'}.",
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
