"""One-time welcome message when CUTIE is added to a new Discord server."""

import logging

import discord

log = logging.getLogger(__name__)

SUPPORT_INVITE = "https://discord.gg/YbWXXzNQvB"


def build_bot_added_message() -> tuple[discord.Embed, discord.ui.View]:
    embed = discord.Embed(
        title="୨୧ CUTIE IS HERE! ✨",
        description=(
            "Thank you for adding **CUTIE** to your server! 💗\\n"
            "Your cute all-in-one Discord companion is ready to help make your community "
            "fun, organized, and safer.\\n\\n"
            "♡ **WHAT I CAN DO**\\n"
            "🌷 Welcome & Goodbye cards\\n"
            "🎀 Auto Roles, Tickets & Applications\\n"
            "⭐ Levels, Ranks & Leaderboards\\n"
            "💞 Cute GIF Interactions & Love tools\\n"
            "🎮 Pokémon, Polls & Custom Message Panels\\n"
            "🛡️ AutoMod, AntiNuke & Server Protection\\n"
            "📺 YouTube Creator Notifications\\n\\n"
            "Need help, updates, or want to meet the CUTIE community?\\n"
            "Come visit our support server below! ♡"
        ),
        color=discord.Color(0xF4B8D7),
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="୨୧ CUTIE • made with care  ♡  Thank you for inviting me!")
    view = discord.ui.View(timeout=None)
    view.add_item(
        discord.ui.Button(
            label="♡ Join LOVE EMPIRE ♛",
            style=discord.ButtonStyle.link,
            url=SUPPORT_INVITE,
        )
    )
    return embed, view


async def send_bot_added_welcome(guild: discord.Guild) -> bool:
    """Send the welcome card once on guild join, choosing a safe writable channel."""
    bot_member = guild.me
    if bot_member is None:
        log.warning("Cannot resolve CUTIE's guild member in guild %s", guild.id)
        return False

    candidates = []
    if guild.system_channel is not None:
        candidates.append(guild.system_channel)
    candidates.extend(
        channel for channel in guild.text_channels
        if channel != guild.system_channel
    )

    for channel in candidates:
        permissions = channel.permissions_for(bot_member)
        if not (permissions.view_channel and permissions.send_messages and permissions.embed_links):
            continue
        embed, view = build_bot_added_message()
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
