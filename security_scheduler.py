"""Scheduled read-only CUTIE security checks.

Runs every three hours and reports configuration findings to the configured
private security log channel. This module never edits roles or server settings.
"""
import asyncio
import logging

import discord

from security import get_security_settings
from security_scan import run_security_scan, scan_embed

log = logging.getLogger("cutie.security.scheduler")
SCAN_INTERVAL_SECONDS = 3 * 60 * 60


async def scheduled_security_scan(bot):
    """Wait before first scan, then scan each available guild every 3 hours."""
    await asyncio.sleep(SCAN_INTERVAL_SECONDS)
    while not bot.is_closed():
        for guild in list(bot.guilds):
            try:
                settings = await get_security_settings(guild.id)
                channel_id = settings.get("log_channel_id")
                channel = guild.get_channel(int(channel_id)) if channel_id else None
                if not isinstance(channel, discord.TextChannel):
                    log.info("Scheduled scan skipped for guild %s: security log channel not configured", guild.id)
                    continue
                findings = await run_security_scan(guild)
                embed = scan_embed(guild, findings)
                embed.title = "🛡️ CUTIE • Scheduled Security Check"
                embed.set_footer(text="Automatic 3-hour read-only scan • No settings changed")
                await channel.send(embed=embed)
                log.info("Scheduled security scan completed for guild %s (%d findings)", guild.id, len(findings))
            except discord.Forbidden:
                log.warning("Scheduled security scan could not post to guild %s security log (permission denied)", guild.id)
            except discord.HTTPException:
                log.exception("Discord API error during scheduled security scan for guild %s", guild.id)
            except Exception:
                log.exception("Scheduled security scan failed safely for guild %s", guild.id)
        await asyncio.sleep(SCAN_INTERVAL_SECONDS)
