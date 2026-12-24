import asyncio
import logging
import random
from urllib.parse import urlparse
from typing import Optional

import aiohttp
import discord
from discord.ext import commands

log = logging.getLogger("cutie.interactions")

GIF_API_BASE = "https://api.gifukai.com/v1"

# Deletes the user's command message only. CUTIE's GIF and caption stay.
COMMAND_DELETE_SECONDS = 15

# command name: (GIF API action, caption category, message)
# With the bot's c./C. prefix, these become C.hug, C.kiss, C.gift, etc.
GIF_ACTIONS = {
    "hug": ("hug", "hug", "૮ ˶ᵔ ᕵ ᔿ ˶ ა {actor} gives {target} a big, cozy hug! ♡"),
    "kiss": ("kiss", "kiss", "૮₍ ˶ᵔ ᕵ ᔿ ₎ა {actor} sends {target} a sweet little kiss! 💗"),
    "miss": ("cry", "miss", "૮꒰ ˶• ༝ •˶꒱ა {actor} misses {target} so much! 💌"),
    "pat": ("pat", "pat", "୨୧ {actor} gently pats {target}. Good job, cutie! 🎀"),
    "cuddle": ("cuddle", "cuddle", "૮ ˶ᵔ ᕵ ᔿ ˶ ა {actor} cuddles up with {target}! 🧸"),
    "wave": ("wave", "wave", "૮₍ ˶ᵔ ᕵ ᔿ ₎ა {actor} waves happily at {target}! 🌷"),
    "slap": ("slap", "slap", "🙈 {actor} gives {target} a silly cartoon bonk! Just playful fun ♡"),
    "smile": ("smile", "smile", "૮ ˶ᵔ ᕵ ᔿ ˶ ა {actor} shares a sweet smile with {target}! ✨"),
    "blush": ("blush", "blush", "૮꒰ ˶ᵔ ᕵ ᔿ ₎ა {actor} gets all shy around {target}! 💞"),
    "comfort": ("pat", "comfort", "🧸 {actor} gives {target} a warm, comforting hug. You matter ♡"),
    "compliment": ("smile", "compliment", "🌸 {actor} tells {target} they're wonderful and deserve a little kindness!"),
    "gift": ("hug", "gift", "🎁 {actor} sends {target} a tiny virtual gift filled with love and sparkles!"),
}

# Keep old command names as aliases so existing users aren't broken.
LEGACY_ALIASES = {
    "hug": ["chug"],
    "kiss": ["ckiss"],
    "miss": ["cmiss"],
    "pat": ["cpat"],
    "cuddle": ["ccuddle"],
    "wave": ["cwave"],
    "slap": ["cslap"],
    "smile": ["csmile"],
    "blush": ["cblush"],
    "comfort": ["ccomfort"],
    "compliment": ["ccompliment"],
    "gift": ["cgift"],
}

CAPTIONS = {
    "hug": ["A warm hug just for you ♡", "Sending cozy hugs and happy vibes 🎀"],
    "kiss": ["A tiny kiss with lots of sweetness 💗", "A little kiss to brighten the day 💌"],
    "miss": ["Aww, someone is being missed today 🥺", "Sending a little 'I miss you' note 💞"],
    "pat": ["Gentle pats and good vibes 🌷", "Pat pat! You're doing great ♡"],
    "cuddle": ["Cozy cuddle time! 🧸", "Snuggle vibes only ୨୧"],
    "wave": ["A cute little hello! 🌸", "Waving with lots of happiness ♡"],
    "slap": ["A silly cartoon moment—just for laughs! 😅", "Playful bonk, no hard feelings ♡"],
    "smile": ["A little smile can make a day brighter ✨", "Smile time! You're appreciated 🌷"],
    "blush": ["Someone is feeling shy today 💞", "A tiny blush and a whole lot of cute ♡"],
    "comfort": ["A gentle reminder: you're not alone 🧸", "Sending comfort, care, and warm vibes ♡"],
    "compliment": ["A sweet compliment to make your day 🌸", "You're appreciated—never forget that 💗"],
    "gift": ["A little virtual gift, just because 🎁", "This tiny gift comes with lots of kindness ♡"],
}

SELF_ALLOWED_COMMANDS = {"hug", "smile", "blush"}


def valid_gif_url(url: str) -> bool:
    """Accept only HTTPS GIF URLs from the configured GIF service."""
    try:
        parsed = urlparse(url)
        return (
            parsed.scheme == "https"
            and parsed.hostname == "cdn.gifukai.com"
            and parsed.path.lower().endswith(".gif")
            and parsed.username is None
            and parsed.password is None
            and parsed.port in (None, 443)
        )
    except (TypeError, ValueError):
        return False


async def fetch_gif(action: str) -> str:
    """Fetch a random GIF URL and validate the API response."""
    timeout = aiohttp.ClientTimeout(total=8)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(f"{GIF_API_BASE}/{action}") as response:
            if response.status != 200:
                raise RuntimeError(f"GIF service returned HTTP {response.status}")
            data = await response.json(content_type=None)

    url = data.get("url") if isinstance(data, dict) else None
    if not isinstance(url, str) or not valid_gif_url(url):
        raise RuntimeError("GIF service returned an invalid media URL")
    return url


def build_caption(action_key: str, actor: str, target: str) -> str:
    """Create a short, cute caption for the interaction."""
    message = GIF_ACTIONS[action_key][2].format(actor=actor, target=target)
    extra = random.choice(CAPTIONS.get(action_key, ["Sending cute vibes ♡"]))
    return f"{message}\n\n╰・{extra}"


def make_interaction_command(command_name: str, api_action: str, caption_key: str):
    async def callback(ctx: commands.Context, member: Optional[discord.Member] = None):
        if ctx.guild is None:
            await ctx.send("Please use this command inside a server! 🎀")
            return

        target = member or ctx.author
        if target.bot:
            await ctx.send("Choose a real server member for this cute interaction, please. 🎀")
            return

        if target.id == ctx.author.id and command_name not in SELF_ALLOWED_COMMANDS:
            await ctx.send("Please mention a member to share this cute moment with. ♡")
            return

        # Schedule deletion of the user's invocation only. Never delete our GIF/caption.
        try:
            await ctx.message.delete(delay=COMMAND_DELETE_SECONDS)
        except discord.HTTPException:
            log.warning("Could not schedule deletion of command message for %s", command_name)

        try:
            gif_url = await fetch_gif(api_action)
            embed = discord.Embed(
                title=f"୨୧ CUTIE • {caption_key.upper()} ♡",
                color=discord.Color(0xF4B8D7),
                timestamp=discord.utils.utcnow(),
            )
            embed.set_image(url=gif_url)

            # Put the interaction caption in the embed footer so it appears
            # directly beneath the GIF, in the same single Discord embed.
            # Embed footer text cannot render Discord mentions. Use readable
            # server display names instead of raw user IDs / <@...> strings.
            actor_name = discord.utils.escape_markdown(ctx.author.display_name)
            target_name = discord.utils.escape_markdown(target.display_name)
            caption = build_caption(command_name, actor_name, target_name)

            # Compact, readable caption below the GIF in the same embed.
            embed.set_footer(
                text=f"{caption}\n୨୧ CUTIE • cute moments, kind vibes ♡"
            )

            # Keep the bot's GIF embed/caption permanently in the channel.
            # Only the user's command message has the 15-second delete timer.
            await ctx.send(
                embed=embed,
                allowed_mentions=discord.AllowedMentions(
                    users=[ctx.author, target],
                    roles=False,
                    everyone=False,
                ),
            )
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            RuntimeError,
            ValueError,
            discord.HTTPException,
        ):
            log.exception("GIF interaction failed for command %s", command_name)
            try:
                await ctx.send(
                    "૮꒰ ˶• ༝ •˶꒱ა The cute GIF is taking a little nap. "
                    "Please try again soon! 💗"
                )
            except discord.HTTPException:
                log.warning("Could not send GIF error message.")

    callback.__name__ = f"command_{command_name}"
    return commands.Command(
        callback,
        name=command_name,
        aliases=LEGACY_ALIASES.get(command_name, []),
        help=f"Cute {caption_key} GIF interaction. Use C.{command_name} @member.",
    )


def register_commands(bot: commands.Bot):
    """Register GIF actions as prefix commands, never as slash commands."""
    for command_name, (api_action, caption_key, _message) in GIF_ACTIONS.items():
        existing = bot.get_command(command_name)
        if existing is not None:
            log.warning("Command %s already exists; skipping duplicate.", command_name)
            continue
        bot.add_command(make_interaction_command(command_name, api_action, caption_key))

    log.info("Registered %s CUTIE GIF prefix commands.", len(GIF_ACTIONS))
