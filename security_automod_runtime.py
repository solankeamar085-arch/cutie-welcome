"""Conservative Automod message detection and safe actions; unsupported actions stay alert-only."""
import logging
import re
import time
from datetime import timedelta
from collections import defaultdict, deque
from urllib.parse import urlparse

import discord
from security_automod import RULES, get_all_automod_configs
from security_whitelist import is_whitelisted

log = logging.getLogger("cutie.security.automod.runtime")
_windows = defaultdict(lambda: deque(maxlen=100))
MAX_TRACKED_KEYS = 5000


def _record_message(key, now, text):
    # Bound the number of per-member histories so large servers cannot grow this
    # process-local detector state indefinitely. Oldest keys are evicted first.
    if key not in _windows and len(_windows) >= MAX_TRACKED_KEYS:
        for stale_key in list(_windows)[:max(1, len(_windows) - MAX_TRACKED_KEYS + 1)]:
            _windows.pop(stale_key, None)
    _windows[key].append((now, text.casefold()))
INVITE_RE = re.compile(r"(?:discord\.gg/|discord(?:app)?\.com/invite/)", re.I)
URL_RE = re.compile(r"https?://[^\s<>]+", re.I)


async def handle_message(message: discord.Message):
    if message.guild is None or message.author.bot:
        return
    guild, member = message.guild, message.author
    try:
        if await is_whitelisted(guild.id, "automod", member.id, {role.id for role in member.roles}):
            return
    except Exception:
        log.exception("Automod whitelist lookup failed; message enforcement skipped fail-closed")
        return

    text = message.content or ""
    now = time.monotonic()
    key = (guild.id, member.id)
    # Load config before recording detector history. If storage is unavailable,
    # the message is skipped entirely rather than contributing to a later
    # spam threshold and triggering delayed enforcement after DB recovery.
    try:
        configs = await get_all_automod_configs(guild.id)
    except Exception:
        log.exception("Automod config batch load failed guild=%s; message skipped fail-closed", guild.id)
        return
    _record_message(key, now, text)
    # RULES order is intentional priority: execute only the first matching
    # enabled rule so one message cannot trigger conflicting/repeated actions.
    for rule in RULES:
        cfg = configs.get(rule)
        if not cfg or not cfg["enabled"]:
            continue
        matched = detect_rule(rule, message, text, cfg, now, key)
        if not matched:
            continue
        # Check the rule-specific whitelist as well as the global Automod
        # exemption above. Otherwise entries such as everyone_here or links
        # would be saved in the UI but silently ignored by runtime enforcement.
        try:
            if await is_whitelisted(guild.id, rule, member.id, {role.id for role in member.roles}):
                continue
        except Exception:
            log.exception("Rule whitelist lookup failed for guild=%s rule=%s; enforcement skipped fail-closed", guild.id, rule)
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
                try:
                    # Import lazily to avoid coupling runtime imports to setup.
                    from security import get_security_settings
                    settings = await get_security_settings(guild.id)
                    # Prefer the rule's explicitly configured alert channel; if
                    # unset or unavailable, fall back to the private security log.
                    channel_id = cfg.get("alert_channel_id")
                    channel = guild.get_channel(int(channel_id)) if channel_id else None
                    if not isinstance(channel, discord.TextChannel):
                        channel_id = settings.get("log_channel_id")
                        channel = guild.get_channel(int(channel_id)) if channel_id else None
                    if isinstance(channel, discord.TextChannel):
                        embed = discord.Embed(
                            title="CUTIE • Automod Alert",
                            description="A configured Automod rule matched a message.",
                            color=discord.Color.orange(),
                            timestamp=discord.utils.utcnow(),
                        )
                        embed.add_field(name="Rule", value=str(rule), inline=True)
                        embed.add_field(name="Member", value=f"{member} (ID: {member.id})", inline=True)
                        embed.add_field(name="Channel", value=f"#{message.channel.name}", inline=True)
                        embed.set_footer(text="CUTIE Security • Automod")
                        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
                    else:
                        log.info("Automod alert not posted: security log channel is not configured")
                except (discord.Forbidden, discord.HTTPException):
                    log.exception("Automod alert could not be sent to security log channel")
                except Exception:
                    log.exception("Automod alert logging-channel lookup failed")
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
                await member.timeout(discord.utils.utcnow() + timedelta(seconds=cfg["timeout_seconds"]), reason=f"CUTIE Automod: {rule}")
            else:
                log.warning("Automod action '%s' is config-only and not executed; rule=%s", action, rule)
        except discord.Forbidden:
            log.warning("Automod action forbidden guild=%s user=%s action=%s", guild.id, member.id, action)
        except discord.HTTPException:
            log.exception("Automod Discord API action failed")

def detect_rule(rule, message, text, cfg, now, key):
    if rule == "spam":
        recent = [body for stamp, body in _windows[key] if now - stamp <= cfg["window_seconds"]]
        return len(recent) >= cfg["threshold"] and len(set(recent)) <= max(1, len(recent) // 3)
    if rule == "mentions":
        # @everyone and @here are represented separately from member/role mentions.
        # Count either broadcast token as one mention so the configured filter sees it.
        mention_count = len(message.mentions) + len(message.role_mentions)
        mention_count += int(bool(getattr(message, "mention_everyone", False)))
        return mention_count >= cfg["max_mentions"]
    if rule == "links":
        urls = URL_RE.findall(text)
        if not urls:
            return False
        allowed = {domain.casefold().strip(".") for domain in cfg["allowed_domains"]}
        if not allowed:
            return True
        hosts = []
        for url in urls:
            try:
                hosts.append((urlparse(url).hostname or "").casefold().rstrip("."))
            except ValueError:
                # Malformed URLs are treated as untrusted links, never as an allowlist match.
                hosts.append("")
        return any(not any(host == domain or host.endswith("." + domain) for domain in allowed) for host in hosts)
    if rule == "invite_links":
        return bool(INVITE_RE.search(text))
    if rule == "bad_words":
        folded = text.casefold()
        for word in cfg["words"]:
            phrase = str(word).strip().casefold()
            if not phrase:
                continue
            # Match whole words/phrases, not accidental substrings inside
            # unrelated words (e.g. "ass" in "class").
            pattern = r"(?<!\w)" + r"\s+".join(re.escape(part) for part in phrase.split()) + r"(?!\w)"
            if re.search(pattern, folded):
                return True
        return False
    if rule == "caps":
        letters = [ch for ch in text if ch.isalpha()]
        return len(text) >= 10 and bool(letters) and sum(ch.isupper() for ch in letters) / len(letters) * 100 >= cfg["max_caps_percent"]
    if rule == "attachments":
        return bool(message.attachments)
    if rule == "everyone_here":
        return bool(getattr(message, "mention_everyone", False))
    return False
