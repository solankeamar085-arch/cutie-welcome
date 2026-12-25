"""Shared staged success feedback for CUTIE Discord features.

Discord cannot animate plain text; CUTIE edits the same embed through a short
loading -> almost-ready -> success sequence, then leaves a feature-specific result.
"""
import asyncio

import discord

DEFAULT_COLOR = 0xF4B8D7
DEFAULT_THEME = "🌸  ✧  💫  ✧  🎀"


def _discord_color(value):
    """Accept a Discord Colour instance or an integer RGB value safely."""
    if isinstance(value, discord.Colour):
        return value
    return discord.Color(value)


def success_embed(title, description, color=DEFAULT_COLOR, theme=DEFAULT_THEME):
    embed = discord.Embed(
        title=f"✨ {title}",
        description=f"{theme}\n\n{description}\n\n╰┈➤ **Completed successfully • CUTIE** 💗",
        color=_discord_color(color),
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="CUTIE • Sweet little success 🌷")
    return embed


def loading_embed(title="CUTIE is working…", color=DEFAULT_COLOR, theme=DEFAULT_THEME):
    embed = discord.Embed(
        title=f"⏳ {title}",
        description=f"{theme}\n\nA little moment… CUTIE is processing your request ♡",
        color=_discord_color(color),
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="CUTIE • Please wait a little 🌷")
    return embed


async def animate_interaction_success(
    interaction, title, description, color=DEFAULT_COLOR, theme=DEFAULT_THEME,
    ephemeral=True, image_url=None
):
    """Send or follow up with a staged confirmation without double-responding."""
    if interaction.response.is_done():
        message = await interaction.followup.send(
            embed=loading_embed("Finishing up…", color, theme),
            ephemeral=ephemeral,
            wait=True,
        )
        edit = message.edit
    else:
        await interaction.response.send_message(
            embed=loading_embed("Saving your cute changes…", color, theme),
            ephemeral=ephemeral,
        )
        edit = interaction.edit_original_response

    await asyncio.sleep(0.25)
    await edit(embed=loading_embed("✨ Almost ready…", color, "🌸  →  💫  →  🎀"))
    await asyncio.sleep(0.25)
    final = success_embed(title, description, color, theme)
    if image_url:
        final.set_image(url=image_url)
    await edit(embed=final)


async def animate_prefix_success(ctx, title, description, color=DEFAULT_COLOR, theme=DEFAULT_THEME, final_embed=None):
    """Send a prefix-command confirmation and animate it by editing one message."""
    message = await ctx.send(embed=loading_embed("Finishing your action…", color, theme))
    await asyncio.sleep(0.25)
    await message.edit(embed=loading_embed("✨ Almost ready…", color, "🌸  →  💫  →  🎀"))
    await asyncio.sleep(0.25)
    await message.edit(embed=final_embed or success_embed(title, description, color, theme))
    return message
