"""CUTIE mention-driven music player (yt-dlp + FFmpeg + discord.py voice)."""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Deque

import aiosqlite
import discord
import yt_dlp
from discord.ext import commands

from config import DB_PATH

log = logging.getLogger("cutie.music")
COLOR = discord.Color(0xF4B8D7)


class MusicExtractionError(RuntimeError):
    """A clean, user-safe explanation for a failed YouTube metadata lookup."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _classify_extraction_error(error: Exception) -> str:
    """Classify common yt-dlp failures without exposing its huge traceback to users."""
    message = str(error).casefold()
    if any(phrase in message for phrase in (
        "sign in to confirm", "confirm you're not a bot", "confirm you’re not a bot",
        "login_required", "bot verification", "not a bot",
    )):
        return "youtube_verification"
    if "private video" in message or "video is private" in message:
        return "unavailable"
    if "age-restricted" in message or "age restricted" in message:
        return "restricted"
    return "extract_failed"
YTDL_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "source_address": "0.0.0.0",
}
FFMPEG_BEFORE = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
FFMPEG_OPTIONS = "-vn"


def _ffmpeg_path() -> str:
    """Resolve FFmpeg explicitly and provide a clear error if the host lacks it."""
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("FFmpeg executable not found in PATH; install FFmpeg on the host")
    return executable


@dataclass
class Track:
    query: str
    title: str
    webpage_url: str
    stream_url: str
    thumbnail: str | None
    duration: int | None
    requester_id: int
    source_name: str = "YouTube"


@dataclass
class GuildPlayer:
    guild_id: int
    voice: discord.VoiceClient
    text_channel: discord.abc.Messageable
    queue: Deque[tuple[str, int]]
    current: Track | None = None
    volume: float = 0.5
    loop: bool = False
    stay_247: bool = False
    resolving: bool = False


players: dict[int, GuildPlayer] = {}
BOT_LOOP: asyncio.AbstractEventLoop | None = None
DB_PATH = Path(DB_PATH)


def _format_duration(seconds: int | None) -> str:
    if not seconds:
        return "Live / Unknown"
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def _query_match(query: str, title: str) -> bool:
    q, t = _normalise(query), _normalise(title)
    if not q or not t:
        return False
    q_tokens = q.split()
    t_tokens = set(t.split())
    overlap = sum(token in t_tokens for token in q_tokens) / max(1, len(q_tokens))
    return q in t or overlap >= 0.80


async def _extract(query: str, requester_id: int) -> Track | None:
    """Try YouTube first; only on its bot-check block, search SoundCloud as backup.

    Never substitute a loosely related result: each provider must pass the same
    title-match check before CUTIE queues the audio stream.
    """
    is_url = query.startswith(("http://", "https://"))

    def work(search_prefix: str, source_name: str):
        options = {**YTDL_OPTIONS, "default_search": search_prefix}
        with yt_dlp.YoutubeDL(options) as ydl:
            target = query if is_url else f"{search_prefix}:{query}"
            result = ydl.extract_info(target, download=False)
            if result and "entries" in result:
                entries = [entry for entry in result.get("entries", []) if entry]
                if not entries:
                    return None
                if is_url:
                    entry = entries[0]
                else:
                    entry = next((item for item in entries if _query_match(query, item.get("title", ""))), None)
                    if entry is None:
                        return None
            else:
                entry = result
            if not entry:
                return None
            return {
                "title": entry.get("title") or "Unknown track",
                "webpage_url": entry.get("webpage_url") or entry.get("original_url") or "",
                "stream_url": entry.get("url") or "",
                "thumbnail": entry.get("thumbnail"),
                "duration": entry.get("duration"),
                "source_name": source_name,
            }

    def soundcloud_work():
        """Search SoundCloud flat first, then resolve exact-title candidates one by one.

        A DRM-protected result must not abort the whole search: skip it and try
        the next exact-title candidate. Never decode, bypass, or play DRM media.
        """
        options = {
            **YTDL_OPTIONS,
            "default_search": "scsearch10",
            "extract_flat": "in_playlist",
            "noplaylist": False,
        }
        with yt_dlp.YoutubeDL(options) as ydl:
            result = ydl.extract_info(f"scsearch10:{query}", download=False)
            entries = [item for item in (result or {}).get("entries", []) if item]
            matched = [item for item in entries if _query_match(query, item.get("title", ""))]
            if not matched:
                log.info("SoundCloud returned no exact title match for %r", query)
                return None
            for candidate in matched:
                track_url = candidate.get("webpage_url") or candidate.get("url")
                if not track_url:
                    continue
                try:
                    entry = ydl.extract_info(track_url, download=False)
                except yt_dlp.utils.DownloadError as candidate_error:
                    log.warning(
                        "Skipping unplayable SoundCloud exact-match result %r: %s",
                        candidate.get("title", query), str(candidate_error)[:300],
                    )
                    continue
                if not entry or not entry.get("url"):
                    log.warning("Skipping SoundCloud result without a stream URL: %r", candidate.get("title", query))
                    continue
                return {
                    "title": entry.get("title") or candidate.get("title") or "Unknown track",
                    "webpage_url": entry.get("webpage_url") or track_url,
                    "stream_url": entry.get("url") or "",
                    "thumbnail": entry.get("thumbnail") or candidate.get("thumbnail"),
                    "duration": entry.get("duration") or candidate.get("duration"),
                    "source_name": "SoundCloud",
                }
            log.warning("All exact-match SoundCloud results were unavailable or DRM-protected for %r", query)
            return None

    try:
        data = await asyncio.to_thread(work, "ytsearch5", "YouTube")
    except yt_dlp.utils.DownloadError as exc:
        reason = _classify_extraction_error(exc)
        log.warning("YouTube extraction failed (%s) for query %r: %s", reason, query, str(exc)[:500])
        if reason != "youtube_verification" or is_url:
            raise MusicExtractionError(reason) from exc
        log.info("Trying SoundCloud search fallback for exact-match query %r", query)
        try:
            data = await asyncio.to_thread(soundcloud_work)
        except yt_dlp.utils.DownloadError as fallback_exc:
            log.warning("SoundCloud fallback failed for query %r: %s", query, str(fallback_exc)[:400])
            raise MusicExtractionError("extract_failed") from fallback_exc
        if not data or not data["stream_url"]:
            raise MusicExtractionError("youtube_verification") from exc
    if not data or not data["stream_url"]:
        return None
    return Track(query, data["title"], data["webpage_url"], data["stream_url"], data["thumbnail"], data["duration"], requester_id, data["source_name"])


def _player_embed(player: GuildPlayer, track: Track) -> discord.Embed:
    embed = discord.Embed(
        title="୨୧ CUTIE • NOW PLAYING ♡",
        description=f"🎧 **[{discord.utils.escape_markdown(track.title)}]({track.webpage_url})**\n"
                    f"⏱️ { _format_duration(track.duration) }  ·  🔊 {round(player.volume * 100)}%  ·  🎼 {track.source_name}\n"
                    f"💗 Requested by <@{track.requester_id}>",
        color=COLOR,
    )
    if track.thumbnail:
        embed.set_thumbnail(url=track.thumbnail)
    embed.set_footer(text="CUTIE Music • Smooth playback, sweet vibes ♡")
    return embed


class MusicControls(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=180)
        self.guild_id = guild_id

    async def _get_player(self, interaction: discord.Interaction) -> GuildPlayer | None:
        player = players.get(self.guild_id)
        if not player or not player.voice.is_connected():
            await interaction.response.send_message("Music player is offline. 💗", ephemeral=True)
            return None
        member = interaction.guild.get_member(interaction.user.id) if interaction.guild else None
        if not member or not member.voice or member.voice.channel != player.voice.channel:
            await interaction.response.send_message("Join CUTIE's voice channel to use music controls. 🎧", ephemeral=True)
            return None
        return player

    @discord.ui.button(label="Pause", emoji="⏸️", style=discord.ButtonStyle.secondary)
    async def pause_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        player = await self._get_player(interaction)
        if player:
            if player.voice.is_playing():
                player.voice.pause()
                await interaction.response.send_message("Paused. 💗", ephemeral=True)
            else:
                await interaction.response.send_message("Nothing is playing right now.", ephemeral=True)

    @discord.ui.button(label="Resume", emoji="▶️", style=discord.ButtonStyle.success)
    async def resume_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        player = await self._get_player(interaction)
        if player:
            if player.voice.is_paused():
                player.voice.resume()
                await interaction.response.send_message("Resumed. 🎶", ephemeral=True)
            else:
                await interaction.response.send_message("Music is not paused.", ephemeral=True)

    @discord.ui.button(label="Skip", emoji="⏭️", style=discord.ButtonStyle.primary)
    async def skip_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        player = await self._get_player(interaction)
        if player:
            if player.voice.is_playing() or player.voice.is_paused():
                player.voice.stop()
                await interaction.response.send_message("Skipping to the next song… 🎵", ephemeral=True)
            else:
                await interaction.response.send_message("Nothing is playing.", ephemeral=True)

    @discord.ui.button(label="Stop", emoji="⏹️", style=discord.ButtonStyle.danger)
    async def stop_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        player = await self._get_player(interaction)
        if player:
            player.queue.clear()
            player.loop = False
            player.voice.stop()
            await interaction.response.send_message("Music stopped and queue cleared. 💗", ephemeral=True)


async def _send_nowplaying(player: GuildPlayer, track: Track):
    try:
        await player.text_channel.send(embed=_player_embed(player, track), view=MusicControls(player.guild_id))
    except (discord.Forbidden, discord.HTTPException):
        log.warning("Could not send now-playing card for guild %s", player.guild_id)


async def _play_next(guild_id: int):
    player = players.get(guild_id)
    if not player or not player.voice.is_connected() or player.resolving:
        return
    if player.loop and player.current:
        query, requester_id = player.current.query, player.current.requester_id
    elif player.queue:
        query, requester_id = player.queue.popleft()
    else:
        player.current = None
        if not player.stay_247:
            try:
                await player.voice.disconnect()
            except discord.HTTPException:
                pass
            players.pop(guild_id, None)
        return
    player.resolving = True
    try:
        try:
            track = await _extract(query, requester_id)
        except MusicExtractionError as extraction_error:
            if extraction_error.reason == "youtube_verification":
                message = (f"୨୧ YouTube verification blocked this host, so CUTIE couldn't find an exact match on its backup source. "
                           f"**{discord.utils.escape_markdown(query)}** was skipped safely; no random song was played. Try later or another title. 💗")
            elif extraction_error.reason == "restricted":
                message = f"୨୧ YouTube marked **{discord.utils.escape_markdown(query)}** as restricted, so CUTIE skipped it. 💗"
            elif extraction_error.reason == "unavailable":
                message = f"୨୧ **{discord.utils.escape_markdown(query)}** is private or unavailable on YouTube. CUTIE skipped it. 💗"
            else:
                message = f"୨୧ CUTIE couldn't read **{discord.utils.escape_markdown(query)}** from YouTube. The track was skipped; check the console for details. 💗"
            try:
                await player.text_channel.send(message)
            except discord.HTTPException:
                pass
            player.resolving = False
            await _play_next(guild_id)
            return
        if not track:
            await player.text_channel.send(f"୨୧ Exact matching song not found for **{discord.utils.escape_markdown(query)}**. I skipped it instead of playing a random song. 💗")
            player.resolving = False
            await _play_next(guild_id)
            return
        player.current = track
        ffmpeg = _ffmpeg_path()
        source = discord.PCMVolumeTransformer(
            discord.FFmpegPCMAudio(track.stream_url, executable=ffmpeg, before_options=FFMPEG_BEFORE, options=FFMPEG_OPTIONS),
            volume=player.volume,
        )
        player.resolving = False
        player.voice.play(source, after=lambda error: _after_track(guild_id, error))
        await _send_nowplaying(player, track)
    except Exception:
        player.resolving = False
        log.exception("Music playback failed in guild %s", guild_id)
        error = "Audio source failed to start. Check FFmpeg and voice dependencies."
        try:
            _ffmpeg_path()
        except RuntimeError as ffmpeg_error:
            error = str(ffmpeg_error)
        try:
            await player.text_channel.send(f"୨୧ CUTIE Music error: {discord.utils.escape_markdown(error)} 💗")
        except discord.HTTPException:
            pass


def _after_track(guild_id: int, error: Exception | None):
    if error:
        log.error("Voice playback error in guild %s: %s", guild_id, error)
    if BOT_LOOP and BOT_LOOP.is_running():
        asyncio.run_coroutine_threadsafe(_play_next(guild_id), BOT_LOOP)
    else:
        log.error("No event loop available to continue music in guild %s", guild_id)


async def _join_member_voice(message: discord.Message) -> GuildPlayer | None:
    if not message.guild or not isinstance(message.author, discord.Member) or not message.author.voice:
        await message.reply("Pehle voice channel join karo, phir CUTIE ko music command do. 🎧", mention_author=False)
        return None
    channel = message.author.voice.channel
    existing = players.get(message.guild.id)
    voice = message.guild.voice_client
    if voice and voice.channel != channel:
        await voice.move_to(channel)
    elif not voice:
        try:
            voice = await channel.connect(timeout=20, reconnect=True)
        except (discord.ClientException, discord.HTTPException, asyncio.TimeoutError):
            await message.reply("Voice channel se connect nahi ho paya. CUTIE permissions aur voice support check karo. 💗", mention_author=False)
            return None
    if existing:
        existing.voice, existing.text_channel = voice, message.channel
        player = existing
    else:
        player = GuildPlayer(message.guild.id, voice, message.channel, deque())
        players[message.guild.id] = player
    return player


async def _save_247(guild_id: int, enabled: bool, channel_id: int | None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO cutie_music_247 (guild_id, enabled, voice_channel_id) VALUES (?, ?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET enabled=excluded.enabled, voice_channel_id=excluded.voice_channel_id",
            (guild_id, int(enabled), channel_id),
        )
        await db.commit()


async def setup(bot: commands.Bot):
    global BOT_LOOP
    BOT_LOOP = bot.loop
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cutie_music_247 (
                guild_id INTEGER PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 0,
                voice_channel_id INTEGER
            )
        """)
        await db.commit()
    log.info("CUTIE Music initialized. Voice requires PyNaCl and system FFmpeg.")


async def restore_247(bot: commands.Bot):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT guild_id, voice_channel_id FROM cutie_music_247 WHERE enabled=1")
        rows = await cur.fetchall()
    for guild_id, channel_id in rows:
        guild = bot.get_guild(guild_id)
        channel = guild.get_channel(channel_id) if guild else None
        if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            log.warning("24/7 channel missing for guild %s; leaving disabled until user sets it again", guild_id)
            await _save_247(guild_id, False, None)
            continue
        try:
            voice = guild.voice_client or await channel.connect(timeout=20, reconnect=True)
            player = players.get(guild_id) or GuildPlayer(guild_id, voice, guild.system_channel or channel, deque())
            player.voice, player.stay_247 = voice, True
            players[guild_id] = player
            log.info("Restored CUTIE Music 24/7 voice connection in guild %s", guild_id)
        except Exception:
            log.exception("Could not restore 24/7 voice connection in guild %s", guild_id)


async def handle_mention(message: discord.Message, bot: commands.Bot):
    if message.author.bot or not message.guild or not bot.user:
        return False
    content = re.sub(rf"<@!?{bot.user.id}>", "", message.content).strip()
    if not content:
        return False
    parts = content.split(maxsplit=1)
    command = parts[0].casefold()
    argument = parts[1].strip() if len(parts) > 1 else ""
    supported = {"play", "stop", "pause", "resume", "skip", "next", "previous", "queue", "volume", "loop", "shuffle", "remove", "clear", "24/7", "247", "lyrics", "nowplaying"}
    if command not in supported:
        return False
    if command == "play":
        if not argument:
            await message.reply("Song name likho: @Cutie play Ranjha 🎵", mention_author=False)
            return True
        player = await _join_member_voice(message)
        if not player:
            return True
        player.queue.append((argument, message.author.id))
        if not player.voice.is_playing() and not player.voice.is_paused() and not player.resolving:
            await message.reply(f"Added **{discord.utils.escape_markdown(argument)}** to CUTIE's music queue. Searching exact match… 💗", mention_author=False)
            await _play_next(message.guild.id)
        else:
            await message.reply(f"Queued **{discord.utils.escape_markdown(argument)}** • Position **{len(player.queue)}** 🎶", mention_author=False)
        return True
    player = players.get(message.guild.id)
    if command in {"24/7", "247"}:
        if argument.casefold() in {"off", "disable", "false"}:
            await _save_247(message.guild.id, False, player.voice.channel.id if player and player.voice.channel else None)
            if player:
                player.stay_247 = False
            await message.reply("୨୧ CUTIE 24/7 mode disabled. 💗", mention_author=False)
            return True
        if not message.author.voice:
            await message.reply("24/7 mode on karne ke liye pehle apne voice channel mein join karo. 🎧", mention_author=False)
            return True
        player = await _join_member_voice(message)
        if player:
            player.stay_247 = True
            await _save_247(message.guild.id, True, player.voice.channel.id)
            await message.reply("୨୧ CUTIE 24/7 mode ON • Main voice channel mein connected rahungi. 💗", mention_author=False)
        return True
    if not player or not player.voice.is_connected():
        await message.reply("Abhi music player active nahi hai. @Cutie play song use karo. 🎵", mention_author=False)
        return True
    if command == "pause":
        if player.voice.is_playing():
            player.voice.pause()
            await message.reply("Music paused. ⏸️", mention_author=False)
        else:
            await message.reply("Koi song abhi play nahi ho raha.", mention_author=False)
    elif command == "resume":
        if player.voice.is_paused():
            player.voice.resume()
            await message.reply("Music resumed. ▶️", mention_author=False)
        else:
            await message.reply("Music pause nahi hai.", mention_author=False)
    elif command in {"skip", "next"}:
        if player.voice.is_playing() or player.voice.is_paused():
            player.voice.stop()
            await message.reply("Next song… ⏭️", mention_author=False)
        else:
            await message.reply("Koi song play nahi ho raha.", mention_author=False)
    elif command == "stop":
        player.queue.clear()
        player.loop = False
        player.voice.stop()
        await message.reply("Music stop aur queue clear ho gayi. 💗", mention_author=False)
    elif command == "previous":
        await message.reply("Previous song history isn't available yet. 💗", mention_author=False)
    elif command == "queue":
        lines = [f"Now: {discord.utils.escape_markdown(player.current.title)}"] if player.current else ["Now: Nothing playing"]
        lines += [f"{i}. {discord.utils.escape_markdown(q)}" for i, (q, _) in enumerate(list(player.queue)[:10], start=1)]
        await message.reply(embed=discord.Embed(title="୨୧ CUTIE • MUSIC QUEUE ♡", description="\n".join(lines), color=COLOR), mention_author=False)
    elif command == "volume":
        try:
            value = int(argument)
            if not 0 <= value <= 100:
                raise ValueError
        except ValueError:
            await message.reply("Volume 0 se 100 tak set karo: @Cutie volume 50", mention_author=False)
            return True
        player.volume = value / 100
        if player.voice.source and isinstance(player.voice.source, discord.PCMVolumeTransformer):
            player.voice.source.volume = player.volume
        await message.reply(f"Volume set to **{value}%** 🔊", mention_author=False)
    elif command == "loop":
        player.loop = not player.loop
        await message.reply(f"Song loop **{'ON' if player.loop else 'OFF'}** 🔁", mention_author=False)
    elif command == "shuffle":
        import random
        items = list(player.queue)
        random.shuffle(items)
        player.queue = deque(items)
        await message.reply("Queue shuffled. 🎶", mention_author=False)
    elif command == "remove":
        try:
            index = int(argument) - 1
            items = list(player.queue)
            if not 0 <= index < len(items):
                raise ValueError
            removed = items.pop(index)
            player.queue = deque(items)
            await message.reply(f"Removed **{discord.utils.escape_markdown(removed[0])}** from queue. 💗", mention_author=False)
        except ValueError:
            await message.reply("Queue item number do: @Cutie remove 2", mention_author=False)
    elif command == "clear":
        player.queue.clear()
        await message.reply("Queue cleared. 💗", mention_author=False)
    elif command == "nowplaying":
        if player.current:
            await message.reply(embed=_player_embed(player, player.current), view=MusicControls(message.guild.id), mention_author=False)
        else:
            await message.reply("Nothing is playing right now. 🎵", mention_author=False)
    elif command == "lyrics":
        await message.reply("Lyrics search isn't enabled in this first music release. 💗", mention_author=False)
    return True
