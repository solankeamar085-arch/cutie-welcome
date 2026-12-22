import logging
from pathlib import Path

import discord

from database import get_settings

log = logging.getLogger(__name__)

def format_message(template: str, member: discord.Member) -> str:
    """Safely replace CUTIE's supported welcome placeholders."""
    safe_name = discord.utils.escape_markdown(member.display_name)
    safe_server = discord.utils.escape_markdown(member.guild.name)
    replacements = {
        "{user}": member.mention,
        "{username}": safe_name,
        "{member}": safe_name,
        "{server}": safe_server,
        "{count}": str(member.guild.member_count or 0),
    }
    for placeholder, value in replacements.items():
        template = template.replace(placeholder, value)
    return template

async def build_welcome(member: discord.Member):
    settings = await get_settings(member.guild.id)
    embed = discord.Embed(
        description=format_message(settings["message"], member),
        color=discord.Color(settings["color"]),
    )
    embed.set_author(
        name=f"{member.display_name} joined {member.guild.name}",
        icon_url=member.display_avatar.url,
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    if settings["footer"]:
        embed.set_footer(text=settings["footer"])
    embed.timestamp = discord.utils.utcnow()

    image_file = None
    saved_path = settings.get("image_path")
    if saved_path:
        path = Path(saved_path)
        if path.is_file():
            image_file = discord.File(path, filename=path.name)
            embed.set_image(url=f"attachment://{path.name}")
        else:
            log.warning("Saved welcome image is missing: %s", path)
    elif member.guild.icon:
        embed.set_image(url=member.guild.icon.url)

    return embed, image_file, settings
