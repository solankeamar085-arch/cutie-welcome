import asyncio
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands

from config import TOKEN
from database import get_settings, init_db
from panel import HomePanel, home_embed, ColorStudioPanel
import role_react
import imp_roles
import cutie_audit_logs
import clear_messages
import ticket_apply
import leveling
import overview
import security
import security_protection
import channel_guard
import embed_message
import security_scan
import cute_interactions
import anime_cards
import pokemon_game
import trigger_system
import threat_questions
import music
import poll_system

from welcome import build_welcome, format_message
from bot_added_welcome import send_bot_added_welcome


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
        await anime_cards.setup(self)
        await pokemon_game.setup(self)
        await trigger_system.setup(self)
        await threat_questions.setup(self)
        await music.setup(self)
        await poll_system.setup(self)
        await role_react.setup(self)
        imp_roles.register_command(self)
        await cutie_audit_logs.setup(self)
        clear_messages.register_commands(self)
        await ticket_apply.setup(self)
        await leveling.setup(self)
        await security.setup(self)
        await channel_guard.setup(self)
        security_protection.register(self)
        await embed_message.setup(self)
        cute_interactions.register_commands(self)
        self.weekly_leaderboard_task = asyncio.create_task(leveling.weekly_leaderboard_scheduler(self))
        self.add_view(overview.OverviewView())
        embed_message.register_command(self)
        # discord.py sync() bulk-overwrites the registered global command set
        # with the current local tree. CommandTree has no delete_command API.
        synced = await self.tree.sync()
        local_roots = sorted(command.name for command in self.tree.get_commands())
        local_paths = sorted(command.qualified_name for command in self.tree.walk_commands())
        synced_names = sorted(command.name for command in synced)
        log.info(
            "Command tree audit: %d local top-level commands, %d nested command paths, "
            "%d commands accepted by Discord sync.",
            len(local_roots), len(local_paths), len(synced),
        )
        log.info("Local command roots: %s", ", ".join(local_roots) or "(none)")
        log.info("Registered command paths: %s", ", ".join(local_paths) or "(none)")
        log.info("Discord sync result: %s", ", ".join(synced_names) or "(none)")
        if len(synced) != len(local_roots):
            log.warning(
                "Command sync count mismatch: local roots=%d, Discord returned=%d. "
                "Check command registration errors and the hosting startup log.",
                len(local_roots), len(synced),
            )

bot = CutieBot(command_prefix=["!", "C."], case_insensitive=True, intents=intents)
BOT_STARTED_AT = time.monotonic()
# Run legacy guild-command cleanup once per process only. Later reconnects must
# preserve guild-scoped command overrides installed by signature-mismatch recovery.
GUILD_COMMAND_CLEANUP_DONE = False

@bot.event
async def on_ready():
    log.info("CUTIE is online as %s (ID: %s)", bot.user, bot.user.id if bot.user else "?")
    try:
        await music.restore_247(bot)
    except Exception:
        log.exception("CUTIE Music 24/7 restore failed")
    global GUILD_COMMAND_CLEANUP_DONE
    if GUILD_COMMAND_CLEANUP_DONE:
        log.info("Skipping legacy guild-command cleanup on reconnect; preserving current guild overrides.")
        return
    # Remove old guild-scoped command registrations left behind by earlier
    # versions that copied global commands into every server. Current commands
    # are registered globally in setup_hook; sync an empty guild tree to delete
    # only this bot's stale guild-specific registrations. This cleanup is
    # intentionally one-time: recurring cleanup would erase later recovery overrides.
    GUILD_COMMAND_CLEANUP_DONE = True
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
        if bot.user and bot.user in message.mentions:
            handled = await music.handle_mention(message, bot)
            if handled:
                return
    except Exception:
        log.exception("CUTIE Music mention command failed")
    try:
        await threat_questions.handle_message(message)
    except Exception:
        log.exception("CUTIE Threat question auto-thread handler failed")
    try:
        await trigger_system.handle_message(message)
    except Exception:
        log.exception('CUTIE trigger handler failed')
    try:
        await channel_guard.handle_message(message)
    except Exception:
        log.exception('CUTIE ChannelGuard message handler failed')
    try:
        await leveling.handle_message(message)
    except Exception:
        log.exception("CUTIE leveling message handler failed")
    try:
        from security_automod_runtime import handle_message as handle_automod_message
        await handle_automod_message(message)
    except Exception:
        log.exception("CUTIE Automod message handler failed")
    await bot.process_commands(message)

@bot.event
async def on_guild_join(guild: discord.Guild):
    """Welcome a server when CUTIE is newly added; reconnects do not retrigger this event."""
    try:
        await send_bot_added_welcome(guild)
    except Exception:
        log.exception("Failed to send bot-added welcome in guild %s", guild.id)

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
                content=member.mention,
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

@cute_group.command(name="help", description="Open CUTIE's cute command guide and feature directory")
@app_commands.guild_only()
async def cute_help(interaction: discord.Interaction):
    """Show a detailed, aesthetic guide built from the currently registered slash commands."""
    embed = discord.Embed(
        title="୨୧  CUTIE • COMMAND GUIDE  ♡",
        description=(
            "૮ ˶ᵔ ᵕ ᵔ˶ ა **Hiii! Welcome to CUTIE's little help corner!**\n"
            "Your friendly server companion for welcome cards, community tools and protection.\n\n"
            "✧ **How to use**\n"
            "Type `/` in Discord and choose a command from the suggestions. "
            "Use the command's menus and buttons to configure features step by step.\n"
            "Most setup and moderation tools are private to the person using them."
        ),
        color=discord.Color(0xF4B8D7),
        timestamp=discord.utils.utcnow(),
    )
    embed.set_thumbnail(url=interaction.client.user.display_avatar.url if interaction.client.user else discord.Embed.Empty)
    embed.add_field(
        name="🌷  QUICK START",
        value=(
            "• `/setup` — Open the server setup panel\n"
            "• `/overview` — See CUTIE modules and setup status\n"
            "• `/cute ping` — Check live bot status and latency\n"
            "• `/cute help` — Open this guide anytime"
        ),
        inline=False,
    )
    embed.add_field(
        name="♡  WHAT CUTIE CAN DO",
        value=(
            "✧ Welcome & goodbye messages, customizable cards and colors\n"
            "✧ Reaction roles, tickets, applications and reports\n"
            "✧ XP, levels, ranks and leaderboards\n"
            "✧ Embed Message Studio and interactive buttons\n"
            "✧ ChannelGuard, AutoMod, AntiNuke and security controls\n"
            "✧ Staff tools, cases, whitelist and Security Scan"
        ),
        inline=False,
    )

    commands_by_category = {
        "🌸  WELCOME & SERVER SETUP": [],
        "🎀  COMMUNITY, ANIME & LEVELING": [],
        "🛡️  SECURITY & MODERATION": [],
        "✨  CUTIE, TRIGGERS & OTHER TOOLS": [],
    }
    for command in sorted(interaction.client.tree.walk_commands(), key=lambda item: item.qualified_name):
        path = command.qualified_name
        if path.startswith(("security", "moderate", "case-", "channelguard")):
            category = "🛡️  SECURITY & MODERATION"
        elif path.startswith(("levelranked", "ticket", "apply", "report", "role", "anime")):
            category = "🎀  COMMUNITY, ANIME & LEVELING"
        elif path.startswith(("setup", "welcome", "goodbye", "hex", "embedmessage", "thumbnail")):
            category = "🌸  WELCOME & SERVER SETUP"
        else:
            category = "✨  CUTIE, TRIGGERS & OTHER TOOLS"
        description = (getattr(command, "description", "") or "CUTIE command").strip()
        commands_by_category[category].append(f"`/{path}` — {description}")

    for category, lines in commands_by_category.items():
        if not lines:
            continue
        # Keep each embed field below Discord's 1024-character field-value limit.
        chunks = []
        current = []
        current_length = 0
        for line in lines:
            if current and current_length + len(line) + 1 > 950:
                chunks.append("\n".join(current))
                current = []
                current_length = 0
            current.append(line)
            current_length += len(line) + 1
        if current:
            chunks.append("\n".join(current))
        for index, chunk in enumerate(chunks, start=1):
            field_name = category if index == 1 else f"{category} • continued {index}"
            embed.add_field(name=field_name, value=chunk, inline=False)

    prefix_lines = [f"`C.{name[1:]} @member` — Cute GIF interaction" for name in cute_interactions.GIF_ACTIONS]
    embed.add_field(
        name="💞  PREFIX / GIF COMMANDS",
        value=(
            "These use the message prefix, not `/`. Mention a member after the command.\n"
            + "\n".join(prefix_lines)
        ),
        inline=False,
    )

    embed.add_field(
        name="💗  LITTLE NOTES",
        value=(
            "• Commands requiring server management or moderation permissions are restricted.\n"
            "• CUTIE needs the correct Discord permissions and role position for role/channel actions.\n"
            "• If a command or feature is missing, check `/overview` and the bot host logs.\n"
            "• Keep CUTIE updated and never share your bot token."
        ),
        inline=False,
    )
    embed.set_footer(text="୨୧ CUTIE • made with care  ♡  Use /cute help whenever you need")
    await interaction.response.send_message(embed=embed, ephemeral=True)


@cute_group.command(name="ping", description="Check CUTIE health, gateway, response, uptime and server stats")
@app_commands.guild_only()
async def cute_ping(interaction: discord.Interaction):
    started = time.monotonic()
    avatar = bot.user.display_avatar.url if bot.user else discord.Embed.Empty
    member_total = sum((guild.member_count or 0) for guild in bot.guilds)

    embed = discord.Embed(
        title="୨୧  CUTIE • LIVE STATUS",
        description=(
            "୨୧ **I'm awake & ready to help!**\n"
            "╰・🌷 **Status**  `ONLINE`  ·  All systems purring\n\n"
            "♡ **LIVE DIAGNOSTICS**\n"
            "📡 **Gateway**  `Checking…`\n"
            "💗 **Command response**  `Checking…`\n"
            "⏳ **Uptime**  `Checking…`\n\n"
            "୨୧ **COMMUNITY**\n"
            f"🏡 **Servers**  `{len(bot.guilds):,}`\n"
            f"🐾 **Members**  `{member_total:,}`"
        ),
        color=discord.Color(0xF4B8D7),
        timestamp=discord.utils.utcnow(),
    )
    embed.set_author(name="CUTIE SYSTEM ୨୧", icon_url=avatar)
    embed.set_footer(text="♡ CUTIE • Live diagnostics", icon_url=avatar)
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
        f"🟢 {gateway_ms:.1f} ms" if gateway_ms is not None and gateway_ms < 150
        else f"🟡 {gateway_ms:.1f} ms" if gateway_ms is not None
        else "🔴 Unavailable"
    )
    embed.description = (
        "୨୧ **I'm awake & ready to help!**\n"
        "╰・🌷 **Status**  `ONLINE`  ·  All systems purring\n\n"
        "♡ **LIVE DIAGNOSTICS**\n"
        f"📡 **Gateway**  `{gateway_value}`\n"
        f"💗 **Command response**  `{response_ms:.1f} ms`\n"
        f"⏳ **Uptime**  `{uptime}`\n\n"
        "୨୧ **COMMUNITY**\n"
        f"🏡 **Servers**  `{len(bot.guilds):,}`\n"
        f"🐾 **Members**  `{member_total:,}`"
    )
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
security.register_command(bot)
security_scan.register_command(bot)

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
                # Refresh only the affected group in this guild. Clearing guild commands
                # alone leaves the stale global signature active and causes this error
                # to repeat. A guild-scoped override updates Level/Rank immediately
                # without copying every global command and creating duplicate entries.
                bot.tree.add_command(leveling.level_group, guild=interaction.guild, override=True)
                synced = await bot.tree.sync(guild=interaction.guild)
                log.warning(
                    "Refreshed Level/Rank guild command signature after mismatch; synced %d guild commands.",
                    len(synced),
                )
                await interaction.followup.send(
                    "CUTIE refreshed the Level/Rank command definition for this server. Please run the command again now. 💗",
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
