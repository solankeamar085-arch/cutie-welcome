import logging
from pathlib import Path

import discord

from database import get_settings

log = logging.getLogger(__name__)


def _date(value) -> str:
    return value.strftime("%d %b %Y • %H:%M UTC") if value else "Not available"


def format_message(template: str, member: discord.Member) -> str:
    """Format useful member/server details while escaping user-controlled names."""
    safe_name = discord.utils.escape_markdown(member.display_name)
    safe_username = discord.utils.escape_markdown(member.name)
    safe_server = discord.utils.escape_markdown(member.guild.name)
    replacements = {
        "{user}": safe_name,
        "{mention}": safe_name,
        "{username}": safe_username,
        "{display_name}": safe_name,
        "{member}": safe_name,
        "{server}": safe_server,
        "{server_name}": safe_server,
        "{count}": str(member.guild.member_count or 0),
        "{member_count}": str(member.guild.member_count or 0),
        "{member_id}": str(member.id),
        "{joined_at}": _date(member.joined_at),
        "{created_at}": _date(member.created_at),
        "{account_created}": _date(member.created_at),
        "{server_created}": _date(member.guild.created_at),
    }
    for placeholder, value in replacements.items():
        template = template.replace(placeholder, value)
    return template


async def build_welcome(member: discord.Member):
    settings = await get_settings(member.guild.id)
    embed = discord.Embed(
        title=(settings.get("title") or "A new star just joined! ✨")[:256],
        description=format_message(settings["message"], member)[:4096],
        color=discord.Color(settings["color"]),
    )

    # The server identity sits in the card header; the joining member's avatar
    # is the thumbnail in the upper-right corner. The uploaded image is the banner.
    embed.set_author(
        name=member.guild.name[:256],
        icon_url=member.guild.icon.url if member.guild.icon else discord.Embed.Empty,
    )
    embed.set_thumbnail(url=member.display_avatar.url)

    image_file = None
    saved_path = settings.get("image_path")
    if saved_path:
        path = Path(saved_path)
        if path.is_file():
            image_file = discord.File(path, filename=path.name)
            embed.set_image(url=f"attachment://{path.name}")
        else:
            log.warning("Saved welcome banner is missing: %s", path)

    if settings["footer"]:
        embed.set_footer(text=format_message(settings["footer"], member)[:2048])
    embed.timestamp = discord.utils.utcnow()
    return embed, image_file, settings
