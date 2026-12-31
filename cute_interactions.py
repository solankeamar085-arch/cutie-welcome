import asyncio
import logging
import random
from urllib.parse import urlparse

import aiohttp
import discord
from discord.ext import commands

log = logging.getLogger("cutie.interactions")

GIF_API_BASE = "https://api.gifukai.com/v1"
GIF_CAPTION_SECONDS = 15
GIF_ACTIONS = {
    "chug": ("hug", "hug", "૮ ˶ᵔ ᵕ ᵔ˶ ა {target} gets a big, cozy hug from {actor}! ♡"),
    "ckiss": ("kiss", "kiss", "૮₍ ˶ᵔ ᵕ ᵔ˶ ₎ა {actor} sends {target} a sweet little kiss! 💗"),
    "cmiss": ("cry", "miss", "૮꒰ ˶• ༝ •˶꒱ა {actor} misses {target} so much! 💌"),
    "cpat": ("pat", "pat", "୨୧ {actor} gently pats {target}. Good job, cutie! 🎀"),
    "ccuddle": ("cuddle", "cuddle", "૮ ˶ᵔ ᵕ ᵔ˶ ა {actor} cuddles up with {target}! 🧸"),
    "cwave": ("wave", "wave", "૮₍ ˶ᵔ ᵕ ᔿ ₎ა {actor} waves happily at {target}! 🌷"),
    "cslap": ("slap", "slap", "🙈 {actor} gives {target} a silly cartoon bonk! Just playful fun ♡"),
    "csmile": ("smile", "smile", "૮ ˶ᵔ ᵕ ᵔ˶ ა {actor} shares a sweet smile with {target}! ✨"),
    "cblush": ("blush", "blush", "૮꒰ ˶ᵔ ᵕ ᵔ˶ ꒱ა {actor} gets all shy around {target}! 💞"),
    "ccomfort": ("pat", "comfort", "🧸 {actor} is here for {target} with a warm, comforting hug. You matter ♡"),
    "ccompliment": ("smile", "compliment", "🌸 {actor} tells {target} they're wonderful and deserve a little kindness!"),
    "cgift": ("hug", "gift", "🎁 {actor} sends {target} a tiny virtual gift filled with love and sparkles!"),
}

CAPTIONS = {
    "hug": ["A warm hug just for you ♡", "Sending cozy hugs and happy vibes 🎀"],
    "kiss": ["A tiny kiss with lots of sweetness 💗", "A little kiss to brighten the day 💌"],
    "miss": ["Aww, someone is being missed today 🥺", "Sending a little 'I miss you' note 💞"],
    "pat": ["Gentle pats and good vibes 🌷", "Pat pat! You're doing great ♡"],
    "cuddle": ["Cozy cuddle time! 🧸", "Snuggle vibes only ୨୧"],
    "wave": ["A cute little hello! 🌸", "Waving with lots of happiness ♡"],
    "slap": ["A silly cartoon moment—just for laughs! 😅", "Playful bonk, no hard feelings ♡"],
    "smile": ["A little smile can make a day brighter ✨", "Smile time! You're lovely just as you are 🌷"],
    "blush": ["Someone is feeling shy today 💞", "A tiny blush and a whole lot of cute ♡"],
    "comfort": ["A gentle reminder: you're not alone 🧸", "Sending comfort, care, and warm vibes ♡"],
    "compliment": ["A sweet compliment to make your day 🌸", "You're appreciated—never forget that 💗"],
    "gift": ["A little virtual gift, just because 🎁", "This tiny gift comes with lots of kindness ♡"],
}


def valid_gif_url(url: str) -> bool:
    """Only accept HTTPS GIF media URLs from the configured GIF service."""
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.hostname == "cdn.gifukai.com" and parsed.path.lower().endswith(".gif")


async def fetch_gif(action: str) -> str:
    """Fetch a random GIF URL from Gifukai; raise a friendly handled error on failure."""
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
    """Create a short, cute, non-explicit caption for the interaction."""
    template = random.choice(GIF_ACTIONS[action_key][2].split("|")) if "|" in GIF_ACTIONS[action_key][2] else GIF_ACTIONS[action_key][2]
    message = template.format(actor=actor, target=target)
    extra = random.choice(CAPTIONS[GIF_ACTIONS[action_key][1]])
    return f"{message}\n\n╰・{extra}"


def make_interaction_command(command_name: str, api_action: str, caption_key: str):
    async def callback(ctx: commands.Context, user: discord.Member):
        if user.bot:
            await ctx.reply("Choose a server member for this cute interaction, please. 🎀", mention_author=False)
            return
        if user.id == ctx.author.id and command_name not in {"csmile", "cblush"}:
            await ctx.reply("Choose another member for this interaction. ♡", mention_author=False)
            return
        try:
            gif_url = await fetch_gif(api_action)
            caption = build_caption(command_name, ctx.author.mention, user.mention)
            embed = discord.Embed(
                title=f"୨୧ LOVE • {caption_key.upper()} ♡",
                description=caption,
                color=discord.Color(0xF4B8D7),
                timestamp=discord.utils.utcnow(),
            )
            embed.set_image(url=gif_url)
            embed.set_footer(text="୨୧ LOVE • cute moments, kind vibes ♡")
            sent = await ctx.send(embed=embed, allowed_mentions=discord.AllowedMentions(users=[ctx.author, user], roles=False, everyone=False))
            try:
                await ctx.message.delete()
            except (discord.NotFound, discord.Forbidden):
                pass

            # Keep the GIF post itself; only clear its text caption after the
            # short-lived caption window. This avoids deleting the GIF message.
            await asyncio.sleep(GIF_CAPTION_SECONDS)
            embed.description = None
            try:
                await sent.edit(embed=embed)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                log.debug("Could not clear timed GIF caption for message %s", sent.id)
        except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError, ValueError):
            log.exception("GIF interaction failed for command %s", command_name)
            await ctx.reply("૮꒰ ˶• ༝ •˶꒱ The cute GIF is taking a little nap. Please try again soon! 💗", mention_author=False)

    callback.__name__ = f"command_{command_name}"
    return commands.Command(callback, name=command_name[1:] if command_name.startswith("c") else command_name)


def register_commands(bot: commands.Bot):
    """Register message-prefix commands such as L.kiss @member, not slash commands."""
    for command_name, (api_action, caption_key, _message) in GIF_ACTIONS.items():
        bot.add_command(make_interaction_command(command_name, api_action, caption_key))
