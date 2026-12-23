import logging

import time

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
    # Remove old guild-scoped command registrations left behind by earlier
    # versions that copied global commands into every server. Current commands
    # are registered globally in setup_hook; sync an empty guild tree to delete
    # only this bot's stale guild-specific registrations.
    for guild in bot.guilds:
        try:
            bot.tree.clear_commands(guild=guild)
            await bot.tree.sync(guild=guild)
            log.info("Cleared stale guild-specific slash commands for guild %s", guild.id)
        except Exception:
            log.exception("Failed to clear stale guild-specific slash commands for guild %s", guild.id)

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

BOT_STARTED_AT = time.monotonic()

@bot.event
async def on_ready():
    log.info("CUTIE is online as %s (ID: %s)", bot.user, bot.user.id if bot.user else "?")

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
        settings = await get_settings(member.guild.id)
        auto_key = "auto_bot_role_ids" if member.bot else "auto_member_role_ids"
        enabled_key = "auto_bot_enabled" if member.bot else "auto_member_enabled"
        if settings.get(enabled_key):
            me = member.guild.me
            if me and me.guild_permissions.manage_roles:
                role_ids = [x for x in str(settings.get(auto_key) or "").split(",") if x.isdigit()]
                roles = [member.guild.get_role(int(x)) for x in role_ids]
                roles = [r for r in roles if r and not r.is_default() and not r.managed and r < me.top_role]
                if roles:
                    try:
                        await member.add_roles(*roles, reason="CUTIE Auto Role on member join")
                        log.info("Auto Role assigned: guild=%s member=%s bot=%s roles=%s", member.guild.id, member.id, member.bot, len(roles))
                    except discord.Forbidden:
                        log.warning("Auto Role denied by Discord role hierarchy/permissions: guild=%s member=%s", member.guild.id, member.id)
                    except discord.HTTPException:
                        log.exception("Auto Role API failure: guild=%s member=%s", member.guild.id, member.id)
            else:
                log.warning("Auto Role enabled but CUTIE lacks Manage Roles: guild=%s", member.guild.id)
        if member.bot:
            return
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


cute_group = app_commands.Group(name="cute", description="CUTIE bot utilities")

@cute_group.command(name="ping", description="Check CUTIE health, gateway, response, uptime and server stats")
@app_commands.guild_only()
async def cute_ping(interaction: discord.Interaction):
    started = time.monotonic()
    embed = discord.Embed(
        title="୨୧ CUTIE • Ping",
        description="♡ **I'm awake & ready to help!**\n> 🌷 **Status:** Online • All systems purring",
        color=discord.Color(0xF4B8D7),
        timestamp=discord.utils.utcnow(),
    )
    avatar = bot.user.display_avatar.url if bot.user else discord.Embed.Empty
    embed.set_author(name="CUTIE SYSTEM", icon_url=avatar)
    embed.add_field(name="🌐 Gateway", value="**Checking…**", inline=True)
    embed.add_field(name="💓 Response", value="**Checking…**", inline=True)
    embed.add_field(name="⏱️ Uptime", value="**Checking…**", inline=True)
    embed.add_field(name="🏠 Servers", value=f"**{len(bot.guilds):,}**", inline=True)
    member_total = sum((guild.member_count or 0) for guild in bot.guilds)
    embed.add_field(name="🐾 Members", value=f"**{member_total:,}**", inline=True)
    embed.set_footer(text="♡ CUTIE • Live bot diagnostics", icon_url=avatar)
    await interaction.response.send_message(embed=embed)

    response_ms = (time.monotonic() - started) * 1000
    gateway_ms = bot.latency * 1000 if bot.latency is not None else None
    uptime_seconds = max(0, int(time.monotonic() - BOT_STARTED_AT))
    days, remainder = divmod(uptime_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)
    uptime_parts = []
    if days:
        uptime_parts.append(f"{days}d")
    if hours or days:
        uptime_parts.append(f"{hours}h")
    if minutes or hours or days:
        uptime_parts.append(f"{minutes}m")
    uptime_parts.append(f"{seconds}s")
    uptime = " ".join(uptime_parts)
    gateway_value = (
        f"🟢 **{gateway_ms:.1f} ms**" if gateway_ms is not None and gateway_ms < 150
        else f"🟡 **{gateway_ms:.1f} ms**" if gateway_ms is not None
        else "🔴 **Unavailable**"
    )
    embed.set_field_at(0, name="📡 Gateway", value=gateway_value, inline=True)
    embed.set_field_at(
        1,
        name=f"💓 Response · 🌸 {response_ms:.1f} ms",
        value="Command answered",
        inline=True,
    )
    embed.set_field_at(2, name="⏳ Uptime", value=f"🕰️ **{uptime}**", inline=True)
    await interaction.edit_original_response(embed=embed)

bot.tree.add_command(cute_group)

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
        command = interaction.command
        command_path = getattr(command, "qualified_name", "unknown")
        log.error(
            "CommandSignatureMismatch: path=%s discord_command_id=%s guild=%s options=%s",
            command_path, interaction.data.get("id"), interaction.guild_id,
            list(interaction.data.get("options", [])),
        )
        try:
            if interaction.guild is not None:
                if not interaction.response.is_done():
                    await interaction.response.defer(ephemeral=True, thinking=True)
                # Clear only guild-specific registrations. Never copy global commands
                # into the guild tree; that creates a duplicate server-scoped set.
                bot.tree.clear_commands(guild=interaction.guild)
                await bot.tree.sync(guild=interaction.guild)
                log.warning("Cleared guild-specific application command registrations after signature mismatch.")
                await interaction.followup.send(
                    "Removed outdated server-specific command registrations. CUTIE syncs its commands globally at startup; allow Discord a little time to refresh, then try again. 💗",
                    ephemeral=True,
                )
            else:
                message = "This command's Discord definition is out of date. Please try again in a server."
                if interaction.response.is_done():
                    await interaction.followup.send(message, ephemeral=True)
                else:
                    await interaction.response.send_message(message, ephemeral=True)
        except Exception:
            log.exception("Automatic command signature mismatch recovery failed")
            try:
                if interaction.response.is_done():
                    await interaction.followup.send("Command refresh failed. Please restart CUTIE and check the host logs.", ephemeral=True)
                else:
                    await interaction.response.send_message("Command refresh failed. Please restart CUTIE and check the host logs.", ephemeral=True)
            except discord.HTTPException:
                pass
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
