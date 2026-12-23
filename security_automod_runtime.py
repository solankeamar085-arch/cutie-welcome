"""Conservative Automod message detection and safe actions; unsupported actions stay alert-only."""
import logging
import re
import time
from collections import defaultdict, deque

import discord
from security_automod import RULES, get_automod_config
from security_whitelist import is_whitelisted

log = logging.getLogger("cutie.security.automod.runtime")
_windows = defaultdict(lambda: deque(maxlen=100))
INVITE_RE = re.compile(r"(?:discord\.gg/|discord(?:app)?\.com/invite/)", re.I)
URL_RE = re.compile(r"https?://[^\s<>]+", re.I)


async def handle_message(message: discord.Message):
    if message.guild is None or message.author.bot:
        return
    guild, member = message.guild, message.author
    try:
        if await is_whitelisted(guild.id, "automod", "member", member.id):
            return
        if any(await is_whitelisted(guild.id, "automod", "role", role.id) for role in member.roles):
            return
    except Exception:
        log.exception("Automod whitelist lookup failed; message enforcement skipped fail-closed")
        return

    text = message.content or ""
    checks = {
        "spam": len(text.strip()) > 0,
        "mentions": len(message.mentions) + len(message.role_mentions) > 0,
        "links": bool(URL_RE.search(text)),
        "invite_links": bool(INVITE_RE.search(text)),
        "bad_words": False,
        "caps": len(text) >= 10 and sum(ch.isupper() for ch in text) / max(1, sum(ch.isalpha() for ch in text)) * 100 >= 75,
        "attachments": bool(message.attachments),
    }
    now = time.monotonic()
    key = (guild.id, member.id)
    _windows[key].append((now, text.casefold()))
    for rule in RULES:
        try:
            cfg = await get_automod_config(guild.id, rule)
        except Exception:
            log.exception("Automod config load failed guild=%s rule=%s; skip", guild.id, rule)
            continue
        if not cfg["enabled"]:
            continue
        matched = checks.get(rule, False)
        if rule == "spam":
            recent = [body for stamp, body in _windows[key] if now - stamp <= cfg["window_seconds"]]
            matched = len(recent) >= cfg["threshold"] and len(set(recent)) <= max(1, len(recent) // 3)
        elif rule == "mentions":
            matched = len(message.mentions) + len(message.role_mentions) >= cfg["max_mentions"]
        elif rule == "bad_words":
            matched = any(word in text.casefold() for word in cfg["words"])
        elif rule == "links":
            urls = URL_RE.findall(text)
            if cfg["allowed_domains"]:
                matched = any(not any(domain in url.casefold() for domain in cfg["allowed_domains"]) for url in urls)
        if not matched:
            continue
        await _execute_actions(message, rule, cfg)
        break


async def _execute_actions(message, rule, cfg):
    guild, member = message.guild, message.author
    me = guild.me
    for action in cfg["punishments"]:
        try:
            if action == "alert":
                log.warning("Automod match guild=%s user=%s rule=%s", guild.id, member.id, rule)
            elif action == "delete_message":
                if me and me.guild_permissions.manage_messages:
                    await message.delete()
                else:
                    log.warning("Automod cannot delete: missing Manage Messages")
            elif action == "timeout":
                if not isinstance(member, discord.Member) or not me or not me.guild_permissions.moderate_members:
                    log.warning("Automod cannot timeout: missing permission or member cache")
                    continue
                if member == guild.owner or member == me or member.top_role >= me.top_role:
                    log.warning("Automod timeout skipped due to hierarchy/owner")
                    continue
                await member.timeout(discord.utils.utcnow() + discord.timedelta(seconds=cfg["timeout_seconds"]), reason=f"CUTIE Automod: {rule}")
            else:
                log.warning("Automod action '%s' is config-only and not executed; rule=%s", action, rule)
        except discord.Forbidden:
            log.warning("Automod action forbidden guild=%s user=%s action=%s", guild.id, member.id, action)
        except discord.HTTPException:
            log.exception("Automod Discord API action failed")
