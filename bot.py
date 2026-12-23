import logging

import discord
from discord import app_commands
from discord.ext import commands

from config import TOKEN
from database import get_settings, init_db
from panel import HomePanel, home_embed, ColorStudioPanel
import role_react
import ticket_apply
import leveling
import overview

from welcome import build_welcome, format_message


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("cutie")

intents = discord.Intents.default()
intents.members = True  # Enable Server Members Intent in the Developer Portal.
intents.message_content = True  # Enable Message Content Intent in the Developer Portal for XP.

class CutieBot(commands.Bot):
    async def setup_hook(self):
        await init_db()
        await role_react.setup(self)
        await ticket_apply.setup(self)
        await leveling.setup(self)
        self.add_view(overview.OverviewView())
        # discord.py sync() bulk-overwrites the registered global command set
        # with the current local tree. CommandTree has no delete_command API.
        synced = await self.tree.sync()
        log.info("Synced %d application commands.", len(synced))

bot = CutieBot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    log.info("CUTIE is online as %s (ID: %s)", bot.user, bot.user.id if bot.user else "?")
    # Commands are registered globally. Remove obsolete guild-specific copies
    # that may retain older option signatures and override the global versions.
    if not getattr(bot, "_cleared_stale_guild_commands", False):
        for guild in bot.guilds:
            try:
                bot.tree.clear_commands(guild=guild)
                # Publish current global definitions as guild commands too.
                # Guild sync is immediate and avoids stale schema mismatch during global propagation.
                bot.tree.copy_global_to(guild=guild)
                synced_guild = await bot.tree.sync(guild=guild)
                log.info("Refreshed guild command definitions for guild %s (%d commands)", guild.id, len(synced_guild))
            except discord.HTTPException:
                log.exception("Failed to clear stale guild command copies for guild %s", guild.id)
        bot._cleared_stale_guild_commands = True

@bot.event
async def on_message(message: discord.Message):
    try:
        await leveling.handle_message(message)
    except Exception:
        log.exception("CUTIE leveling message handler failed")
    await bot.process_commands(message)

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

@bot.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent):
    try:
        await role_react.handle_raw_reaction(bot, payload, True)
    except Exception:
        log.exception("CUTIE reaction-role add handler failed")

@bot.event
async def on_raw_reaction_remove(payload: discord.RawReactionActionEvent):
    try:
        await role_react.handle_raw_reaction(bot, payload, False)
    except Exception:
        log.exception("CUTIE reaction-role remove handler failed")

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
bot.tree.add_command(app_commands.Command(name="overview", description="Show CUTIE module and system overview", callback=overview.overview_command))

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
    elif isinstance(error, app_commands.CommandSignatureMismatch):
        command_path = interaction.command.qualified_name if interaction.command else "unknown"
        log.error(
            "Command schema mismatch for %s (Discord command ID: %s; incoming option keys: %s)",
            command_path,
            interaction.command_id,
            list((interaction.data or {}).get("options", [])),
        )
        try:
            if interaction.guild is not None:
                if not interaction.response.is_done():
                    await interaction.response.defer(ephemeral=True)
                bot.tree.copy_global_to(guild=interaction.guild)
                synced = await bot.tree.sync(guild=interaction.guild)
                log.warning(
                    "Mismatch recovery refreshed guild %s command IDs: %s",
                    interaction.guild.id,
                    [(cmd.name, cmd.id) for cmd in synced],
                )
                await interaction.followup.send(
                    "CUTIE refreshed this server's command definitions. Please run the command again. 💗",
                    ephemeral=True,
                )
            else:
                message = "This command's schema is out of date. Please run it again in your server."
                if interaction.response.is_done():
                    await interaction.followup.send(message, ephemeral=True)
                else:
                    await interaction.response.send_message(message, ephemeral=True)
        except Exception:
            log.exception("Automatic command schema recovery failed for %s", command_path)
            try:
                if interaction.response.is_done():
                    await interaction.followup.send("Command sync failed. Please check the bot host logs.", ephemeral=True)
                else:
                    await interaction.response.send_message("Command sync failed. Please check the bot host logs.", ephemeral=True)
            except discord.HTTPException:
                log.warning("Could not send command recovery error response.")
        return
    else:
        command_path = interaction.command.qualified_name if interaction.command else "unknown"
        log.exception("Application command failed for %s (command ID: %s)", command_path, interaction.command_id, exc_info=error)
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
