"""One-time welcome card when CUTIE is added to a Discord server."""

import logging

import discord

log = logging.getLogger(__name__)
SUPPORT_INVITE = "https://discord.gg/JBsSWHm4vj"


def build_bot_added_message(bot_avatar_url: str | None = None) -> tuple[discord.Embed, discord.ui.View]:
    """Build a compact, polished welcome embed with CUTIE's avatar."""
    embed = discord.Embed(
        title="୨୧  CUTIE IS HERE!",
        description=(
            "Thanks for inviting **CUTIE** to your server ♡\n"
            "Your cute all-in-one companion is ready for welcome cards, community tools, "
            "fun interactions and server protection.\n\n"
            "Need help or want to meet the community?\n"
            "Join our support server below!"
        ),
        color=discord.Color(0xB9A2E8),
    )
    if bot_avatar_url:
        embed.set_author(name="CUTIE ୨୧", icon_url=bot_avatar_url)
        embed.set_thumbnail(url=bot_avatar_url)
    embed.set_footer(text="♡ CUTIE • made with care")
    view = discord.ui.View(timeout=None)
    view.add_item(
        discord.ui.Button(
            label="♡ Join CHHAVA empire ♛",
            style=discord.ButtonStyle.link,
            url=SUPPORT_INVITE,
        )
    )
    return embed, view


async def send_bot_added_welcome(guild: discord.Guild) -> bool:
    """Send the compact welcome card once on guild join, using a safe writable channel."""
    bot_member = guild.me
    if bot_member is None:
        log.warning("Cannot resolve CUTIE's guild member in guild %s", guild.id)
        return False

    candidates = []
    if guild.system_channel is not None:
        candidates.append(guild.system_channel)
    candidates.extend(channel for channel in guild.text_channels if channel != guild.system_channel)

    for channel in candidates:
        permissions = channel.permissions_for(bot_member)
        if not (permissions.view_channel and permissions.send_messages and permissions.embed_links):
            continue
        avatar_url = bot_member.display_avatar.url
        embed, view = build_bot_added_message(avatar_url)
        try:
            await channel.send(
                embed=embed,
                view=view,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            log.info("Sent bot-added welcome in guild %s, channel %s", guild.id, channel.id)
            return True
        except discord.HTTPException:
            log.exception("Could not send bot-added welcome in guild %s, channel %s", guild.id, channel.id)

    log.warning("No writable text channel found for bot-added welcome in guild %s", guild.id)
    return False
