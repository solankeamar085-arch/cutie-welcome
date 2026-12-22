import logging
import discord
from discord import app_commands
from discord.ext import commands
from config import TOKEN, IMAGE_DIR
from database import init_db, get_settings, save_settings
from panel import WelcomePanel
from welcome import build_welcome

logging.basicConfig(level=logging.INFO)
intents = discord.Intents.default()
intents.members = True

class CutieBot(commands.Bot):
    async def setup_hook(self):
        await init_db()
        await self.tree.sync()
        logging.info("CUTIE slash commands synced.")

bot = CutieBot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    logging.info("CUTIE online as %s", bot.user)

@bot.event
async def on_member_join(member: discord.Member):
    embed, file, settings = await build_welcome(member)
    if not settings["enabled"] or not settings["channel_id"]:
        return
    channel = member.guild.get_channel(settings["channel_id"])
    if channel and channel.permissions_for(member.guild.me).send_messages:
        try:
            await channel.send(embed=embed, file=file, allowed_mentions=discord.AllowedMentions(users=True))
        finally:
            if file:
                file.close()

@bot.event
async def on_member_remove(member: discord.Member):
    settings = await get_settings(member.guild.id)
    if not settings["goodbye_enabled"]:
        return
    channel_id = settings.get("goodbye_channel_id") or settings.get("channel_id")
    channel = member.guild.get_channel(channel_id) if channel_id else None
    if channel:
        embed = discord.Embed(description=f"**{discord.utils.escape_markdown(member.display_name)}** has left the server. We'll miss you 💗",
                              color=discord.Color(settings["color"]))
        embed.set_thumbnail(url=member.display_avatar.url)
        await channel.send(embed=embed)

@bot.tree.command(name="welcome", description="Open CUTIE welcome configuration panel")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def welcome_panel(interaction: discord.Interaction):
    settings = await get_settings(interaction.guild_id)
    embed = discord.Embed(title="🎀 CUTIE Welcome Setup",
                          description="Configure welcome messages for this server. Settings are saved separately for every server.",
                          color=discord.Color(settings["color"]))
    embed.add_field(name="Status", value="ON" if settings["enabled"] else "OFF", inline=True)
    channel = interaction.guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
    embed.add_field(name="Channel", value=channel.mention if channel else "Not selected", inline=True)
    embed.add_field(name="Image", value="Uploaded" if settings["image_path"] else "No image uploaded", inline=True)
    embed.add_field(name="Message variables", value="`{user}` • `{server}` • `{count}`", inline=False)
    await interaction.response.send_message(embed=embed, view=WelcomePanel(interaction.guild_id), ephemeral=True)

@bot.tree.command(name="welcome_image", description="Upload or replace the welcome card image")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.describe(image="Upload an image file here (URL is not accepted)")
async def welcome_image(interaction: discord.Interaction, image: discord.Attachment):
    if not image.content_type or not image.content_type.startswith("image/"):
        await interaction.response.send_message("Please upload an image attachment.", ephemeral=True)
        return
    if image.size > 8 * 1024 * 1024:
        await interaction.response.send_message("Image must be 8 MB or smaller.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    suffix = image.filename.rsplit(".", 1)[-1].lower() if "." in image.filename else "png"
    if suffix not in {"png", "jpg", "jpeg", "gif", "webp"}:
        suffix = "png"
    path = IMAGE_DIR / f"{interaction.guild_id}.{suffix}"
    await image.save(path)
    settings = await get_settings(interaction.guild_id)
    settings["image_path"] = str(path)
    await save_settings(interaction.guild_id, settings)
    await interaction.followup.send("Welcome image uploaded and saved 🎀", ephemeral=True)

@bot.tree.command(name="welcome_test", description="Send a welcome card preview to the configured channel")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def welcome_test(interaction: discord.Interaction):
    settings = await get_settings(interaction.guild_id)
    channel = interaction.guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
    if not channel:
        await interaction.response.send_message("First set a welcome channel using /welcome.", ephemeral=True)
        return
    embed, file, _ = await build_welcome(interaction.user)
    try:
        await channel.send(embed=embed, file=file)
    finally:
        if file:
            file.close()
    await interaction.response.send_message("Preview sent to the welcome channel 🎀", ephemeral=True)

@bot.tree.command(name="goodbye", description="Toggle goodbye message system")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def goodbye(interaction: discord.Interaction):
    settings = await get_settings(interaction.guild_id)
    settings["goodbye_enabled"] = 0 if settings["goodbye_enabled"] else 1
    await save_settings(interaction.guild_id, settings)
    await interaction.response.send_message(f"Goodbye is now {'ON' if settings['goodbye_enabled'] else 'OFF'}.", ephemeral=True)

@welcome_panel.error
@welcome_image.error
@welcome_test.error
@goodbye.error
async def command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        message = "You need Manage Server permission to configure CUTIE."
    else:
        logging.exception("Slash command error", exc_info=error)
        message = "Something went wrong. Check the bot host logs."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)

if not TOKEN or TOKEN == "PASTE_YOUR_DISCORD_BOT_TOKEN_HERE":
    raise RuntimeError("Set DISCORD_TOKEN in your host environment or .env file before starting CUTIE.")

bot.run(TOKEN)
