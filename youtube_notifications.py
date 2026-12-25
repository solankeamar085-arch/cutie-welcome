"""CUTIE YouTube upload notifications with a private /yt setup control panel."""
import asyncio
import logging
import re
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

import aiohttp
import discord
import yt_dlp
from discord import app_commands
from discord.ext import commands

from config import DB_PATH

log = logging.getLogger("cutie.youtube")
PINK = 0xF4B8D7
MAX_CREATORS = 50
POLL_SECONDS = 300
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}


def normalize_creator_input(value):
    """Normalize a YouTube channel URL, share URL, or handle to a clean profile URL."""
    raw = value.strip()
    if not raw:
        raise ValueError("Enter a YouTube channel URL or handle.")
    if re.fullmatch(r"@?[A-Za-z0-9._-]+", raw):
        raw = "https://www.youtube.com/@" + raw.lstrip("@")
    try:
        parsed = urlparse(raw)
    except ValueError as exc:
        raise ValueError("That YouTube URL is invalid.") from exc
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.hostname.lower() not in YOUTUBE_HOSTS:
        raise ValueError("Use an official YouTube channel URL or @handle.")
    path = parsed.path.strip("/")
    if not (path.startswith("@") or path.startswith("channel/UC") or path.startswith("user/") or path.startswith("c/")):
        raise ValueError("Use a channel profile URL (not a video, playlist or search link).")
    checks = (
        ("channel/", r"channel/UC[\w-]+", "Invalid YouTube channel ID format."),
        ("user/", r"user/[A-Za-z0-9._-]+", "Invalid legacy YouTube username format."),
        ("c/", r"c/[A-Za-z0-9._-]+", "Invalid custom YouTube channel URL format."),
        ("@", r"@[A-Za-z0-9._-]+", "Invalid YouTube handle format."),
    )
    for prefix, pattern, message in checks:
        if path.startswith(prefix) and not re.fullmatch(pattern, path):
            raise ValueError(message)
    normalized = "https://www.youtube.com/" + path
    return normalized, path.split("/")[-1]


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    import sqlite3
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


async def setup(bot: commands.Bot):
    with connect() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS cutie_yt_config (
            guild_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1,
            channel_id INTEGER, notification_types TEXT NOT NULL DEFAULT 'video,shorts,live', template TEXT NOT NULL DEFAULT '🎬 **{creator} uploaded a new video!**\n{title}\n{url}'
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS cutie_yt_creators (
            creator_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
            source_url TEXT NOT NULL, handle TEXT NOT NULL, channel_id TEXT,
            last_video_id TEXT, enabled INTEGER NOT NULL DEFAULT 1,
            UNIQUE(guild_id,source_url)
        )""")
        config_columns = {row[1] for row in con.execute("PRAGMA table_info(cutie_yt_config)")}
        if "notification_types" not in config_columns:
            con.execute("ALTER TABLE cutie_yt_config ADD COLUMN notification_types TEXT NOT NULL DEFAULT 'video,shorts,live'")
        con.execute("CREATE TABLE IF NOT EXISTS cutie_yt_seen (creator_id INTEGER NOT NULL, feed_type TEXT NOT NULL, last_video_id TEXT NOT NULL, PRIMARY KEY(creator_id,feed_type))")
        con.execute("CREATE INDEX IF NOT EXISTS cutie_yt_guild_idx ON cutie_yt_creators(guild_id)")
        con.commit()
    group = app_commands.Group(name="yt", description="CUTIE YouTube notification tools")
    @group.command(name="setup", description="Open YouTube notification control panel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def yt_setup(interaction: discord.Interaction):
        await interaction.response.send_message(embed=await panel_embed(interaction.guild), view=YTPanel(interaction.guild.id), ephemeral=True)
    bot.tree.add_command(group)
    task = getattr(bot, "_cutie_youtube_task", None)
    if task is None or task.done():
        bot._cutie_youtube_task = asyncio.create_task(notification_loop(bot))


def get_config(guild_id):
    with connect() as con:
        row = con.execute("SELECT * FROM cutie_yt_config WHERE guild_id=?", (guild_id,)).fetchone()
        if row:
            return dict(row)
        con.execute("INSERT INTO cutie_yt_config(guild_id) VALUES(?)", (guild_id,))
        con.commit()
        return dict(con.execute("SELECT * FROM cutie_yt_config WHERE guild_id=?", (guild_id,)).fetchone())


def update_config(guild_id, **values):
    allowed = {"enabled", "channel_id", "notification_types", "template"}
    values = {k: v for k, v in values.items() if k in allowed}
    if not values:
        return
    with connect() as con:
        con.execute("UPDATE cutie_yt_config SET " + ", ".join(f"{k}=?" for k in values) + " WHERE guild_id=?",
                    (*values.values(), guild_id))
        con.commit()


async def panel_embed(guild):
    config = get_config(guild.id)
    with connect() as con:
        rows = con.execute("SELECT handle,enabled FROM cutie_yt_creators WHERE guild_id=? ORDER BY creator_id DESC", (guild.id,)).fetchall()
    destination = guild.get_channel(config["channel_id"]) if config["channel_id"] else None
    embed = discord.Embed(
        title="🎀 CUTIE • YouTube Notification Studio",
        description="Add creators, choose where alerts go, and customize upload notifications. Settings are saved per server. 💗",
        color=PINK,
    )
    embed.add_field(name="🔔 Notifications", value="🟢 ON" if config["enabled"] else "⚪ OFF", inline=True)
    embed.add_field(name="📨 Destination", value=destination.mention if destination else "Not selected", inline=True)
    embed.add_field(name="📺 Creators", value=f"{len(rows)}/{MAX_CREATORS}", inline=True)
    selected_types = set((config.get("notification_types") or "video,shorts,live").split(","))
    type_labels = {"video": "Videos", "shorts": "Shorts", "live": "Live uploads"}
    embed.add_field(name="🎞️ Notify for", value=", ".join(type_labels[t] for t in ("video", "shorts", "live") if t in selected_types) or "None", inline=False)
    if rows:
        names = [f"{'🟢' if row['enabled'] else '⚪'} {discord.utils.escape_markdown(row['handle'])}" for row in rows[:15]]
        if len(rows) > 15:
            names.append(f"… and {len(rows)-15} more")
        embed.add_field(name="Your channel list", value="\n".join(names), inline=False)
    embed.add_field(name="✨ Alerts", value="Selected feed types • checks every 5 minutes • each feed starts with a quiet baseline. Live feed alerts are upload/listing notices, not guaranteed exact live-start pings.", inline=False)
    embed.set_footer(text="Manage Server required • CUTIE ♡")
    return embed


class AddCreatorModal(discord.ui.Modal, title="📺 Add YouTube Creator"):
    source = discord.ui.TextInput(label="Channel URL or @handle", placeholder="https://youtube.com/@creator or @creator", max_length=200)
    def __init__(self, guild_id):
        super().__init__()
        self.guild_id = guild_id
    async def on_submit(self, interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Manage Server permission is required in the server that opened this panel.", ephemeral=True)
        try:
            normalized, handle = normalize_creator_input(str(self.source.value))
        except ValueError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        # Defer immediately so Discord's short modal-response deadline is met.
        # Every later failure is logged and surfaced to the user; never leave a
        # deferred modal silently spinning if YouTube, SQLite, or panel rendering fails.
        await interaction.response.defer(ephemeral=True)
        log.info("YouTube creator add started for guild %s: %s", self.guild_id, normalized)
        try:
            # Resolve to YouTube's canonical channel ID before saving, so @handles,
            # legacy URLs and /channel/UC... links cannot create duplicate entries.
            async with aiohttp.ClientSession() as session:
                channel_id = await resolve_channel_id(session, normalized)
            if not channel_id:
                log.warning("YouTube creator profile could not be resolved for guild %s: %s", self.guild_id, normalized)
                return await interaction.followup.send(
                    "Couldn't find/verify that YouTube channel. Please check the URL or try again later.",
                    ephemeral=True,
                )
            with connect() as con:
                con.execute("BEGIN IMMEDIATE")
                existing = con.execute(
                    "SELECT 1 FROM cutie_yt_creators WHERE guild_id=? AND (source_url=? OR channel_id=?)",
                    (self.guild_id, normalized, channel_id),
                ).fetchone()
                if existing:
                    con.rollback()
                    return await interaction.followup.send(
                        "That YouTube creator is already added to this server (same channel, even if the URL differs).",
                        ephemeral=True,
                    )
                count = con.execute("SELECT COUNT(*) FROM cutie_yt_creators WHERE guild_id=?", (self.guild_id,)).fetchone()[0]
                if count >= MAX_CREATORS:
                    con.rollback()
                    return await interaction.followup.send(
                        "This server reached the 50 creator limit. Remove one first.",
                        ephemeral=True,
                    )
                con.execute(
                    "INSERT INTO cutie_yt_creators(guild_id,source_url,handle,channel_id) VALUES(?,?,?,?)",
                    (self.guild_id, normalized, handle, channel_id),
                )
                con.commit()
            log.info("YouTube creator saved for guild %s: %s (channel ID %s)", self.guild_id, normalized, channel_id)
            # Discord component interactions support ephemeral followups, but an
            # animated success is more reliable as a short-lived standalone embed.
            success = discord.Embed(
                title="୨୧  Creator Saved!  ✨",
                description=f"૮ ˶ᵔ ᵕ ᵔ˶ ა **{discord.utils.escape_markdown(handle)}** is now on your YouTube alert list!\n\n🎀 Notifications are ready to configure.",
                color=PINK,
            )
            success.set_footer(text="CUTIE • YouTube Studio")
            await interaction.followup.send(embed=success, ephemeral=True)
            await interaction.followup.send(embed=await panel_embed(interaction.guild), view=YTPanel(self.guild_id), ephemeral=True)
        except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError) as exc:
            log.warning("Could not resolve YouTube creator profile %s for guild %s: %s", normalized, self.guild_id, exc)
            await interaction.followup.send(
                "Couldn't verify that YouTube channel right now. Check the URL and try again in a moment.",
                ephemeral=True,
            )
        except Exception:
            log.exception("YouTube creator add failed unexpectedly for guild %s: %s", self.guild_id, normalized)
            await interaction.followup.send(
                "⚠️ I couldn't finish adding that creator. The error was logged; please try again or check the CUTIE hosting console.",
                ephemeral=True,
            )


class RemoveCreatorModal(discord.ui.Modal, title="🧹 Remove YouTube Creator"):
    handle = discord.ui.TextInput(label="Exact creator handle", placeholder="@creator", max_length=100)
    def __init__(self, guild_id):
        super().__init__()
        self.guild_id = guild_id
    async def on_submit(self, interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Manage Server permission is required in the server that opened this panel.", ephemeral=True)
        value = str(self.handle.value).strip().lstrip("@")
        with connect() as con:
            matches = con.execute("SELECT creator_id FROM cutie_yt_creators WHERE guild_id=? AND handle IN (?,?)",
                                  (self.guild_id, value, "@" + value)).fetchall()
            if matches:
                ids = [row["creator_id"] for row in matches]
                con.executemany("DELETE FROM cutie_yt_seen WHERE creator_id=?", ((creator_id,) for creator_id in ids))
                cur = con.execute("DELETE FROM cutie_yt_creators WHERE creator_id IN (" + ",".join("?" for _ in ids) + ")", ids)
                removed = cur.rowcount
            else:
                removed = 0
            con.commit()
        if not removed:
            return await interaction.response.send_message("Creator not found. Use the exact handle shown in the panel.", ephemeral=True)
        await interaction.response.send_message(embed=await panel_embed(interaction.guild), view=YTPanel(self.guild_id), ephemeral=True)


class TemplateModal(discord.ui.Modal, title="💌 Customize YouTube Alert"):
    template = discord.ui.TextInput(label="Message template", style=discord.TextStyle.paragraph, max_length=1500,
        default="🎬 **{creator} uploaded a new video!**\n{title}\n{url}")
    def __init__(self, guild_id, current):
        super().__init__()
        self.guild_id = guild_id
        self.template.default = current
    async def on_submit(self, interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Manage Server permission is required in the server that opened this panel.", ephemeral=True)
        update_config(self.guild_id, template=str(self.template.value))
        await interaction.response.send_message("✨ YouTube alert template saved!", ephemeral=True)


class YTPanel(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.add_item(YTChannelSelect(guild_id))
        self.add_item(YTTypeSelect(guild_id))
    async def interaction_check(self, interaction):
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is required.", ephemeral=True)
            return False
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This panel belongs to another server.", ephemeral=True)
            return False
        return True
    @discord.ui.button(label="Add Creator", emoji="➕", style=discord.ButtonStyle.success, row=1)
    async def add(self, interaction, button):
        await interaction.response.send_modal(AddCreatorModal(self.guild_id))
    @discord.ui.button(label="Toggle Notifications", emoji="🔔", style=discord.ButtonStyle.primary, row=1)
    async def toggle(self, interaction, button):
        config = get_config(self.guild_id)
        update_config(self.guild_id, enabled=0 if config["enabled"] else 1)
        await interaction.response.edit_message(embed=await panel_embed(interaction.guild), view=self)
    @discord.ui.button(label="Edit Message", emoji="💌", style=discord.ButtonStyle.secondary, row=1)
    async def edit_template(self, interaction, button):
        await interaction.response.send_modal(TemplateModal(self.guild_id, get_config(self.guild_id)["template"]))
    @discord.ui.button(label="Test Preview", emoji="🧪", style=discord.ButtonStyle.secondary, row=2)
    async def test(self, interaction, button):
        config = get_config(self.guild_id)
        channel = interaction.guild.get_channel(config["channel_id"]) if config["channel_id"] else None
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("Choose a notification channel first.", ephemeral=True)
        permissions = channel.permissions_for(interaction.guild.me)
        if not permissions.send_messages or not permissions.embed_links:
            return await interaction.response.send_message("CUTIE needs Send Messages and Embed Links permissions in the selected channel.", ephemeral=True)
        if not permissions.view_channel:
            return await interaction.response.send_message("CUTIE also needs View Channel permission in the selected channel.", ephemeral=True)
        sample = config["template"].replace("{creator}", "@samplecreator").replace("{title}", "A sample YouTube upload").replace("{url}", "https://youtu.be/VIDEO_ID")
        await interaction.response.defer(ephemeral=True)
        await channel.send(embed=discord.Embed(title="🧪 YouTube Test Preview", description=sample[:4000], color=PINK).set_footer(text="Test only • Not a real upload"), allowed_mentions=discord.AllowedMentions.none())
        await interaction.followup.send(f"Test preview sent to {channel.mention}.", ephemeral=True)
    @discord.ui.button(label="Remove Creator", emoji="🧹", style=discord.ButtonStyle.danger, row=2)
    async def remove_creator(self, interaction, button):
        await interaction.response.send_modal(RemoveCreatorModal(self.guild_id))
    @discord.ui.button(label="Refresh Panel", emoji="🔄", style=discord.ButtonStyle.secondary, row=2)
    async def refresh(self, interaction, button):
        await interaction.response.edit_message(embed=await panel_embed(interaction.guild), view=self)


class YTChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, guild_id):
        super().__init__(placeholder="📨 Choose notification channel", channel_types=[discord.ChannelType.text, discord.ChannelType.news], min_values=1, max_values=1, row=0)
        self.guild_id = guild_id
    async def callback(self, interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Manage Server permission is required.", ephemeral=True)
        # ChannelSelect may return an AppCommandChannel, which exposes channel
        # metadata but not permissions_for(). Resolve it to a guild TextChannel
        # before checking permissions or saving the destination.
        selected = self.values[0]
        channel = interaction.guild.get_channel(selected.id)
        if channel is None:
            try:
                channel = await interaction.guild.fetch_channel(selected.id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return await interaction.response.send_message(
                    "I couldn't access that channel. Check CUTIE's channel permissions and try again.",
                    ephemeral=True,
                )
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message(
                "Please choose a server text or announcement channel.", ephemeral=True
            )
        permissions = channel.permissions_for(interaction.guild.me)
        if not permissions.view_channel or not permissions.send_messages or not permissions.embed_links:
            return await interaction.response.send_message("Please choose a channel where CUTIE has View Channel, Send Messages and Embed Links permissions.", ephemeral=True)
        update_config(self.guild_id, channel_id=channel.id)
        await interaction.response.edit_message(embed=await panel_embed(interaction.guild), view=YTPanel(self.guild_id))


class YTTypeSelect(discord.ui.Select):
    def __init__(self, guild_id):
        config = get_config(guild_id)
        selected = set((config.get("notification_types") or "video,shorts,live").split(","))
        options = [
            discord.SelectOption(label="Regular videos", value="video", emoji="🎬", default="video" in selected),
            discord.SelectOption(label="Shorts", value="shorts", emoji="📱", default="shorts" in selected),
            discord.SelectOption(label="Live uploads", value="live", emoji="🔴", default="live" in selected),
        ]
        super().__init__(placeholder="🎞️ Choose alert types (multi-select)", min_values=1, max_values=3, options=options, row=3)
        self.guild_id = guild_id
    async def callback(self, interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Manage Server permission is required.", ephemeral=True)
        selected = sorted(set(self.values))
        update_config(self.guild_id, notification_types=",".join(selected))
        with connect() as con:
            con.execute("DELETE FROM cutie_yt_seen WHERE feed_type NOT IN (" + ",".join("?" for _ in selected) + ") AND creator_id IN (SELECT creator_id FROM cutie_yt_creators WHERE guild_id=?)", (*selected, self.guild_id))
            con.commit()
        await interaction.response.edit_message(embed=await panel_embed(interaction.guild), view=self.view)


async def resolve_channel_id(session, source_url):
    match = re.search(r"/channel/(UC[\w-]+)", source_url)
    if match:
        return match.group(1)
    async with session.get(source_url, timeout=aiohttp.ClientTimeout(total=20), headers={"User-Agent": "Mozilla/5.0 CUTIE-YouTube-Alerts"}) as response:
        if response.status != 200:
            raise RuntimeError(f"Profile fetch HTTP {response.status}")
        html = await response.text()
    # YouTube changes its profile-page markup frequently. Check several
    # stable channel-ID markers instead of relying on only one JSON field.
    patterns = (
        r'"channelId"\s*:\s*"(UC[\w-]+)"',
        r'"browseId"\s*:\s*"(UC[\w-]+)"',
        r'"externalId"\s*:\s*"(UC[\w-]+)"',
        r'<meta[^>]+itemprop="channelId"[^>]+content="(UC[\w-]+)',
        r'<meta[^>]+content="(UC[\w-]+)"[^>]+itemprop="channelId"',
        r'<link[^>]+rel="canonical"[^>]+href="https?://(?:www\.)?youtube\.com/channel/(UC[\w-]+)',
        r'https?://(?:www\.)?youtube\.com/channel/(UC[\w-]+)',
    )
    for pattern in patterns:
        match = re.search(pattern, html, re.IGNORECASE)
        if match:
            return match.group(1)

    # YouTube profile HTML is frequently changed or served differently to
    # automated clients. yt-dlp's maintained YouTube extractor is a fallback.
    def extract_profile_id():
        options = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extract_flat": True,
            "socket_timeout": 20,
        }
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(source_url, download=False)
        if not isinstance(info, dict):
            return None
        candidates = [info.get("channel_id"), info.get("id")]
        for entry in info.get("entries") or []:
            if isinstance(entry, dict):
                candidates.extend((entry.get("channel_id"), entry.get("channel")))
        return next((value for value in candidates if isinstance(value, str) and re.fullmatch(r"UC[\w-]+", value)), None)

    try:
        return await asyncio.to_thread(extract_profile_id)
    except Exception as exc:
        log.warning("yt-dlp couldn't resolve YouTube profile %s: %s", source_url, exc)
        return None


async def fetch_entries(session, channel_id, feed_type="video"):
    # YouTube category feeds: UULF=regular videos, UUSH=Shorts, UULV=live uploads.
    playlist_prefix = {"video": "UULF", "shorts": "UUSH", "live": "UULV"}.get(feed_type)
    if not playlist_prefix:
        raise ValueError(f"Unsupported YouTube feed type: {feed_type}")
    url = "https://www.youtube.com/feeds/videos.xml?playlist_id=" + playlist_prefix + channel_id[2:]
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as response:
        if response.status != 200:
            raise RuntimeError(f"YouTube feed HTTP {response.status}")
        data = await response.text()
    root = ET.fromstring(data)
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    entries = []
    for entry in root.findall("a:entry", ns):
        video_id = entry.findtext("yt:videoId", namespaces=ns)
        if not video_id:
            continue
        title = entry.findtext("a:title", namespaces=ns) or "New YouTube Video"
        link = entry.find("a:link", ns)
        entries.append({
            "id": video_id,
            "title": title,
            "url": link.attrib.get("href") if link is not None else "https://www.youtube.com/watch?v=" + video_id,
        })
    return entries


async def fetch_latest(session, channel_id, feed_type="video"):
    """Compatibility helper returning the newest feed entry, if any."""
    entries = await fetch_entries(session, channel_id, feed_type)
    return entries[0] if entries else None


def entries_after_baseline(entries, baseline_id):
    """Return unseen entries oldest-to-newest; if baseline fell out of feed, use current feed."""
    if not entries:
        return []
    for index, entry in enumerate(entries):
        if entry["id"] == baseline_id:
            return list(reversed(entries[:index]))
    # Feed history is limited. If the baseline has aged out, safely rebaseline
    # rather than risk repeating old alerts whose delivery state is unknown.
    return None


async def notification_loop(bot):
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            with connect() as con:
                creators = [dict(row) for row in con.execute("SELECT * FROM cutie_yt_creators WHERE enabled=1").fetchall()]
            async with aiohttp.ClientSession() as session:
                for creator in creators:
                    try:
                        if not creator["channel_id"]:
                            resolved = await resolve_channel_id(session, creator["source_url"])
                            if not resolved:
                                log.warning("Could not resolve YouTube channel ID for creator %s", creator["creator_id"])
                                continue
                            with connect() as con:
                                con.execute("UPDATE cutie_yt_creators SET channel_id=? WHERE creator_id=?", (resolved, creator["creator_id"]))
                                con.commit()
                            creator["channel_id"] = resolved

                        config = get_config(creator["guild_id"])
                        selected_types = set((config.get("notification_types") or "video,shorts,live").split(","))
                        for feed_type in ("video", "shorts", "live"):
                            if feed_type not in selected_types:
                                continue
                            entries = await fetch_entries(session, creator["channel_id"], feed_type)
                            if not entries:
                                continue

                            with connect() as con:
                                seen = con.execute(
                                    "SELECT last_video_id FROM cutie_yt_seen WHERE creator_id=? AND feed_type=?",
                                    (creator["creator_id"], feed_type),
                                ).fetchone()
                                if not seen:
                                    # First scan is a baseline: don't announce existing uploads.
                                    con.execute(
                                        "INSERT INTO cutie_yt_seen(creator_id,feed_type,last_video_id) VALUES(?,?,?)",
                                        (creator["creator_id"], feed_type, entries[0]["id"]),
                                    )
                                    con.commit()
                                    continue

                            new_entries = entries_after_baseline(entries, seen["last_video_id"])
                            if new_entries is None:
                                with connect() as con:
                                    con.execute(
                                        "UPDATE cutie_yt_seen SET last_video_id=? WHERE creator_id=? AND feed_type=?",
                                        (entries[0]["id"], creator["creator_id"], feed_type),
                                    )
                                    con.commit()
                                log.warning("YouTube feed baseline aged out for creator %s (%s); safely rebaselined without replaying uncertain history", creator["creator_id"], feed_type)
                                continue
                            if not new_entries:
                                continue
                            if not config["enabled"]:
                                with connect() as con:
                                    con.execute(
                                        "UPDATE cutie_yt_seen SET last_video_id=? WHERE creator_id=? AND feed_type=?",
                                        (entries[0]["id"], creator["creator_id"], feed_type),
                                    )
                                    con.commit()
                                continue

                            channel = bot.get_channel(config["channel_id"]) if config["channel_id"] else None
                            if channel is None and config["channel_id"]:
                                try:
                                    channel = await bot.fetch_channel(config["channel_id"])
                                except discord.NotFound:
                                    channel = None
                                except discord.Forbidden:
                                    log.warning("CUTIE cannot access YouTube destination %s", config["channel_id"])
                                    continue
                            if not isinstance(channel, discord.TextChannel):
                                log.warning("YouTube destination missing for guild %s", creator["guild_id"])
                                continue
                            permissions = channel.permissions_for(channel.guild.me)
                            if not permissions.view_channel or not permissions.send_messages or not permissions.embed_links:
                                log.warning("CUTIE lacks View Channel, Send Messages or Embed Links in YouTube destination %s", channel.id)
                                continue

                            type_label = {
                                "video": "New YouTube Video",
                                "shorts": "New YouTube Short",
                                "live": "YouTube Live Upload",
                            }[feed_type]
                            delivery_failed = False
                            for item in new_entries:
                                message = (
                                    config["template"]
                                    .replace("{creator}", str(creator["handle"]))
                                    .replace("{title}", item["title"])
                                    .replace("{url}", item["url"])
                                )
                                embed = discord.Embed(title="🎬 " + type_label, description=message[:4000], color=PINK)
                                embed.set_footer(text="CUTIE • YouTube Notifications")
                                try:
                                    await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
                                except (discord.HTTPException, discord.Forbidden):
                                    log.exception("YouTube notification delivery failed for creator %s", creator["creator_id"])
                                    delivery_failed = True
                                    break

                                with connect() as con:
                                    con.execute(
                                        "UPDATE cutie_yt_seen SET last_video_id=? WHERE creator_id=? AND feed_type=?",
                                        (item["id"], creator["creator_id"], feed_type),
                                    )
                                    con.commit()
                            if delivery_failed:
                                continue
                    except Exception:
                        log.exception("YouTube poll failed for creator %s", creator["creator_id"])
        except Exception:
            log.exception("CUTIE YouTube notification polling loop failed")
        await asyncio.sleep(POLL_SECONDS)
