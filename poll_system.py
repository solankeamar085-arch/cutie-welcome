"""CUTIE customizable server poll system with persistent voting controls."""
import asyncio
import json
import logging
import re
import sqlite3
import time
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from config import DB_PATH
from success_messages import animate_interaction_success

log = logging.getLogger("cutie.poll")
PINK = 0xF4B8D7
CUSTOM_EMOJI_RE = re.compile(r"<a?:[A-Za-z0-9_]{2,32}:\d{15,22}>")
MAX_OPTIONS = 10


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


async def setup(bot: commands.Bot):
    with connect() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS cutie_poll_config (
            guild_id INTEGER PRIMARY KEY, channel_id INTEGER,
            emojis TEXT NOT NULL DEFAULT '["📊","🌸","💗","✨","🎀"]',
            multi_vote INTEGER NOT NULL DEFAULT 0,
            anonymous INTEGER NOT NULL DEFAULT 0
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS cutie_polls (
            poll_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL, message_id INTEGER,
            question TEXT NOT NULL, options TEXT NOT NULL, emojis TEXT NOT NULL,
            multi_vote INTEGER NOT NULL DEFAULT 0, anonymous INTEGER NOT NULL DEFAULT 0,
            closes_at REAL, closed INTEGER NOT NULL DEFAULT 0,
            created_by INTEGER NOT NULL, created_at REAL NOT NULL
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS cutie_poll_votes (
            poll_id INTEGER NOT NULL, user_id INTEGER NOT NULL, option_indexes TEXT NOT NULL,
            updated_at REAL NOT NULL, PRIMARY KEY(poll_id,user_id)
        )""")
        con.commit()
    register_command(bot)
    # Close timed polls automatically even when nobody clicks their controls.
    expiry_task = getattr(bot, "_cutie_poll_expiry_task", None)
    if expiry_task is None or expiry_task.done():
        bot._cutie_poll_expiry_task = asyncio.create_task(poll_expiry_loop(bot))
    # Restore select/button callbacks for active polls after a process restart.
    with connect() as con:
        rows = con.execute("SELECT poll_id, options FROM cutie_polls WHERE closed=0").fetchall()
    for row in rows:
        try:
            bot.add_view(PollVoteView(row["poll_id"], json.loads(row["options"])))
        except Exception:
            log.exception("Could not restore poll view %s", row["poll_id"])


def get_config(guild_id: int) -> dict:
    with connect() as con:
        row = con.execute("SELECT * FROM cutie_poll_config WHERE guild_id=?", (guild_id,)).fetchone()
        if row:
            return dict(row)
        con.execute("INSERT INTO cutie_poll_config(guild_id) VALUES(?)", (guild_id,))
        con.commit()
        return dict(con.execute("SELECT * FROM cutie_poll_config WHERE guild_id=?", (guild_id,)).fetchone())


def update_config(guild_id: int, **values):
    allowed = {"channel_id", "emojis", "multi_vote", "anonymous"}
    values = {key: value for key, value in values.items() if key in allowed}
    if not values:
        return
    with connect() as con:
        con.execute("UPDATE cutie_poll_config SET " + ", ".join(f"{key}=?" for key in values) + " WHERE guild_id=?",
                    (*values.values(), guild_id))
        con.commit()


def get_poll(poll_id: int):
    with connect() as con:
        row = con.execute("SELECT * FROM cutie_polls WHERE poll_id=?", (poll_id,)).fetchone()
        return dict(row) if row else None


def poll_counts(poll_id: int, option_count: int):
    counts = [0] * option_count
    with connect() as con:
        rows = con.execute("SELECT option_indexes FROM cutie_poll_votes WHERE poll_id=?", (poll_id,)).fetchall()
    for row in rows:
        try:
            for index in json.loads(row["option_indexes"]):
                if isinstance(index, int) and 0 <= index < option_count:
                    counts[index] += 1
        except (TypeError, ValueError):
            log.warning("Ignoring malformed vote row for poll %s", poll_id)
    return counts, len(rows)


def poll_voter_summary(poll: dict, limit_per_option: int = 5):
    """Return voter mentions for public polls; never expose identities for anonymous polls."""
    if bool(poll.get("anonymous", 0)):
        return None
    options = json.loads(poll["options"])
    voters_by_option = [[] for _ in options]
    with connect() as con:
        rows = con.execute(
            "SELECT user_id,option_indexes FROM cutie_poll_votes WHERE poll_id=? ORDER BY updated_at",
            (poll["poll_id"],),
        ).fetchall()
    for row in rows:
        try:
            indexes = json.loads(row["option_indexes"])
        except (TypeError, ValueError):
            log.warning("Ignoring malformed voter row for poll %s", poll["poll_id"])
            continue
        for index in indexes:
            if isinstance(index, int) and 0 <= index < len(options):
                voters_by_option[index].append(int(row["user_id"]))
    lines = []
    for option, voters in zip(options, voters_by_option):
        if not voters:
            continue
        shown = ", ".join(f"<@{user_id}>" for user_id in voters[:limit_per_option])
        if len(voters) > limit_per_option:
            shown += f" and {len(voters) - limit_per_option} more"
        lines.append(f"**{discord.utils.escape_markdown(option)}**: {shown}")
    summary = "\n".join(lines) or "No votes yet."
    return summary[:1021] + "…" if len(summary) > 1024 else summary


def poll_embed(poll: dict, closed: bool | None = None):
    options = json.loads(poll["options"])
    emojis = json.loads(poll["emojis"])
    counts, voter_count = poll_counts(poll["poll_id"], len(options))
    total_votes = sum(counts)
    is_closed = bool(poll["closed"]) if closed is None else closed
    description = []
    for index, option in enumerate(options):
        emoji = emojis[index] if index < len(emojis) else "📊"
        count = counts[index]
        percent = (count / total_votes * 100) if total_votes else 0
        bar = "█" * min(10, round(percent / 10)) + "░" * (10 - min(10, round(percent / 10)))
        description.append(f"{emoji} **{discord.utils.escape_markdown(option)}**\n{bar}  **{count}** vote(s) · {percent:.1f}%")
    embed = discord.Embed(
        title=f"୨୧ CUTIE • {discord.utils.escape_markdown(poll['question'])}",
        description="\n\n".join(description),
        color=discord.Color(PINK),
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(name="Votes", value=f"**{total_votes}** total vote(s) · **{voter_count}** voter(s)", inline=True)
    embed.add_field(name="Voting", value="Multiple choices" if poll["multi_vote"] else "One choice", inline=True)
    embed.add_field(name="Privacy", value="Anonymous" if poll.get("anonymous") else "Public", inline=True)
    if not poll.get("anonymous"):
        embed.add_field(name="Public voters", value=poll_voter_summary(poll), inline=False)
    if poll.get("closes_at"):
        remaining = max(0, int(poll["closes_at"] - time.time()))
        embed.add_field(name="Closes", value="Closed" if is_closed or remaining <= 0 else f"<t:{int(poll['closes_at'])}:R>", inline=True)
    embed.set_footer(text="CUTIE Polls • Choose an option below ♡" if not is_closed else "CUTIE Polls • This poll is closed ♡")
    return embed


def close_poll(poll_id: int):
    with connect() as con:
        con.execute("UPDATE cutie_polls SET closed=1 WHERE poll_id=?", (poll_id,))
        con.commit()


def close_expired_polls(now: float | None = None):
    """Mark due polls closed in SQLite and return their message references."""
    now = time.time() if now is None else now
    with connect() as con:
        rows = con.execute(
            "SELECT poll_id,channel_id,message_id FROM cutie_polls "
            "WHERE closed=0 AND closes_at IS NOT NULL AND closes_at<=?",
            (now,),
        ).fetchall()
        if rows:
            con.executemany("UPDATE cutie_polls SET closed=1 WHERE poll_id=?", ((row["poll_id"],) for row in rows))
            con.commit()
    return rows


async def poll_expiry_loop(bot: commands.Bot):
    """Persistently close timed polls and refresh their messages every 30 seconds."""
    await bot.wait_until_ready()
    while not bot.is_closed():
        rows = close_expired_polls()
        for row in rows:
            poll = get_poll(row["poll_id"])
            if poll and poll.get("message_id"):
                await refresh_poll_message(bot, poll)
        await asyncio.sleep(30)


class PollOptionSelect(discord.ui.Select):
    def __init__(self, poll_id: int, options: list[str], emojis: list[str], multi_vote: bool):
        self.poll_id = poll_id
        select_options = []
        for index, option in enumerate(options):
            emoji = emojis[index] if index < len(emojis) else "📊"
            try:
                emoji_value = discord.PartialEmoji.from_str(emoji) if CUSTOM_EMOJI_RE.fullmatch(emoji) else emoji
                select_options.append(discord.SelectOption(label=option[:100], value=str(index), emoji=emoji_value))
            except (ValueError, TypeError):
                select_options.append(discord.SelectOption(label=option[:100], value=str(index), emoji="📊"))
        super().__init__(
            placeholder="Choose your poll answer(s)…",
            min_values=1,
            max_values=len(select_options) if multi_vote else 1,
            options=select_options,
            custom_id=f"cutie_poll_vote:{poll_id}",
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        poll = get_poll(self.poll_id)
        if not poll or poll["closed"] or (poll["closes_at"] and time.time() >= poll["closes_at"]):
            if poll and not poll["closed"]:
                close_poll(self.poll_id)
                await refresh_poll_message(interaction.client, poll)
            return await interaction.response.send_message("This poll is already closed. ♡", ephemeral=True)
        indexes = sorted({int(value) for value in self.values})
        with connect() as con:
            con.execute("""INSERT INTO cutie_poll_votes(poll_id,user_id,option_indexes,updated_at)
                VALUES(?,?,?,?) ON CONFLICT(poll_id,user_id) DO UPDATE SET
                option_indexes=excluded.option_indexes,updated_at=excluded.updated_at""",
                (self.poll_id, interaction.user.id, json.dumps(indexes), time.time()))
            con.commit()
        await animate_interaction_success(interaction, "Vote Saved! 🌸", "୨୧ Your vote is recorded. Thanks for joining the poll 💗", PINK, "📊  ✧  🌸  ✧  💗")
        await refresh_poll_message(interaction.client, poll)


class PollVoteView(discord.ui.View):
    def __init__(self, poll_id: int, options: list[str], emojis: list[str] | None = None, multi_vote: bool | None = None):
        super().__init__(timeout=None)
        poll = get_poll(poll_id)
        if poll:
            emojis = json.loads(poll["emojis"])
            multi_vote = bool(poll["multi_vote"])
        self.poll_id = poll_id
        self.add_item(PollOptionSelect(poll_id, options, emojis or [], bool(multi_vote)))
        self.close_button = discord.ui.Button(label="Close Poll", emoji="🔒", style=discord.ButtonStyle.secondary,
                                              custom_id=f"cutie_poll_close:{poll_id}", row=1)
        self.close_button.callback = self.close_callback
        self.add_item(self.close_button)

    async def close_callback(self, interaction: discord.Interaction):
        poll = get_poll(self.poll_id)
        if not poll or poll["closed"]:
            return await interaction.response.send_message("This poll is already closed. ♡", ephemeral=True)
        if not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Manage Server permission is required to close a poll. ♡", ephemeral=True)
        close_poll(self.poll_id)
        await animate_interaction_success(interaction, "Poll Closed! 🌸", "Voting is now closed and the poll status is saved.", PINK, "🔒  ✧  📊  ✧  💗")
        await refresh_poll_message(interaction.client, poll)


async def refresh_poll_message(bot, poll: dict):
    channel = bot.get_channel(poll["channel_id"])
    if not isinstance(channel, discord.TextChannel):
        return
    try:
        message = await channel.fetch_message(poll["message_id"])
        closed = bool(poll["closed"]) or (poll["closes_at"] and time.time() >= poll["closes_at"])
        if closed and not poll["closed"]:
            close_poll(poll["poll_id"])
        await message.edit(embed=poll_embed(poll, closed=closed), view=None if closed else PollVoteView(poll["poll_id"], json.loads(poll["options"])))
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        log.exception("Failed to refresh poll message %s", poll["poll_id"])


def parse_options(raw: str):
    options = [item.strip() for item in raw.split("|") if item.strip()]
    if not 2 <= len(options) <= MAX_OPTIONS:
        raise ValueError("Add between 2 and 10 options, separated by |.")
    if any(len(item) > 100 for item in options):
        raise ValueError("Each poll option must be 100 characters or fewer.")
    if len({item.casefold() for item in options}) != len(options):
        raise ValueError("Poll options must be unique.")
    return options


def parse_emojis(raw: str, count: int, defaults: list[str]):
    values = [item.strip() for item in raw.split(",") if item.strip()]
    if not values:
        values = [defaults[index % len(defaults)] for index in range(count)] if defaults else ["📊"] * count
    if len(values) == 1:
        values *= count
    if len(values) != count:
        raise ValueError(f"Provide one emoji for every option ({count}), or one emoji to reuse.")
    for value in values:
        if not (CUSTOM_EMOJI_RE.fullmatch(value) or (len(value) <= 12 and not any(ch.isspace() for ch in value))):
            raise ValueError(f"Invalid emoji '{value[:60]}'. Use Unicode or a server custom emoji like <:name:id>.")
    return values


class NewPollModal(discord.ui.Modal, title="୨୧ CUTIE • Create a Poll"):
    question = discord.ui.TextInput(label="Poll question", placeholder="What should the server decide?", min_length=3, max_length=220)
    options = discord.ui.TextInput(label="Options (separate with |)", placeholder="Yes | No | Maybe", style=discord.TextStyle.paragraph, min_length=3, max_length=1000)
    emojis = discord.ui.TextInput(label="Option emojis (comma-separated)", placeholder="Leave blank for defaults or use server emojis", required=False, max_length=500)
    duration = discord.ui.TextInput(label="Duration in hours (0 = no timer)", placeholder="24", default="24", required=True, max_length=3)
    def __init__(self, guild_id: int):
        super().__init__(timeout=240)
        self.guild_id = guild_id

    async def on_submit(self, interaction: discord.Interaction):
        cfg = get_config(self.guild_id)
        channel = interaction.guild.get_channel(cfg["channel_id"]) if cfg["channel_id"] else None
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("Set a Poll Channel in /poll system first. ♡", ephemeral=True)
        try:
            options = parse_options(self.options.value)
            emojis = parse_emojis(self.emojis.value, len(options), json.loads(cfg["emojis"]))
            hours = int(self.duration.value.strip())
            if not 0 <= hours <= 168:
                raise ValueError("Duration must be 0–168 hours (0 means no timer).")
            question = self.question.value.strip()
        except (ValueError, json.JSONDecodeError) as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        closes_at = time.time() + hours * 3600 if hours else None
        with connect() as con:
            cur = con.execute("""INSERT INTO cutie_polls(guild_id,channel_id,question,options,emojis,multi_vote,
                anonymous,closes_at,closed,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (self.guild_id, channel.id, question, json.dumps(options), json.dumps(emojis),
                 cfg["multi_vote"], cfg["anonymous"], closes_at, 0, interaction.user.id, time.time()))
            poll_id = cur.lastrowid
            con.commit()
        poll = get_poll(poll_id)
        try:
            message = await channel.send(embed=poll_embed(poll), view=PollVoteView(poll_id, options, emojis, cfg["multi_vote"]),
                                        allowed_mentions=discord.AllowedMentions.none())
            with connect() as con:
                con.execute("UPDATE cutie_polls SET message_id=? WHERE poll_id=?", (message.id, poll_id))
                con.commit()

        except (discord.Forbidden, discord.HTTPException):
            close_poll(poll_id)
            log.exception("Failed to publish poll %s in guild %s", poll_id, self.guild_id)
            return await interaction.response.send_message("Couldn't post the poll. Check CUTIE's View Channel, Send Messages and Embed Links permissions. ♡", ephemeral=True)
        await animate_interaction_success(interaction, "Poll Created! 🌸", f"Your customized poll is live in {channel.mention}.", PINK, "📊  ✧  🌸  ✧  💗")


class PollChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, guild_id: int):
        self.guild_id = guild_id
        super().__init__(channel_types=[discord.ChannelType.text], placeholder="🔎 Search poll posting channel…", min_values=1, max_values=1, row=0)

    async def callback(self, interaction: discord.Interaction):
        channel = self.values[0]
        update_config(self.guild_id, channel_id=channel.id)
        await interaction.response.defer()
        await interaction.edit_original_response(embed=panel_embed(self.guild_id), view=PollPanelView(self.guild_id))
        await animate_interaction_success(interaction, "Poll Channel Saved! 🌸", f"New polls will be published in {channel.mention}.", PINK, "📍  ✧  📊  ✧  💗")


class PollPanelView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.add_item(PollChannelSelect(guild_id))

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is required for Poll System settings. ♡", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="New Poll", emoji="📊", style=discord.ButtonStyle.primary, row=1)
    async def new_poll(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(NewPollModal(self.guild_id))

    @discord.ui.button(label="Poll Settings", emoji="⚙️", style=discord.ButtonStyle.secondary, row=1)
    async def settings(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Customize poll voting options below:", view=PollSettingsView(self.guild_id), ephemeral=True)

    @discord.ui.button(label="Refresh Panel", emoji="🔄", style=discord.ButtonStyle.secondary, row=2)
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=panel_embed(self.guild_id), view=PollPanelView(self.guild_id))

    @discord.ui.button(label="Published Polls", emoji="📬", style=discord.ButtonStyle.secondary, row=2)
    async def published(self, interaction: discord.Interaction, button: discord.ui.Button):
        with connect() as con:
            rows = con.execute("SELECT poll_id,channel_id,message_id,question,closed,closes_at FROM cutie_polls WHERE guild_id=? AND message_id IS NOT NULL ORDER BY created_at DESC LIMIT 10", (self.guild_id,)).fetchall()
        if not rows:
            return await interaction.response.send_message("No polls have been published yet. Create your first one with **New Poll**. 🌸", ephemeral=True)
        lines = []
        for row in rows:
            status = "🔒 Closed" if row["closed"] or (row["closes_at"] and time.time() >= row["closes_at"]) else "🟢 Active"
            link = "https://discord.com/channels/" + str(self.guild_id) + "/" + str(row["channel_id"]) + "/" + str(row["message_id"])
            question = discord.utils.escape_markdown(row["question"][:160])
            if len(row["question"]) > 160:
                question += "…"
            lines.append(status + " • **" + question + "**\n<#"+str(row["channel_id"])+"> · [Open poll]("+link+")")
        embed = discord.Embed(title="୨୧ CUTIE • PUBLISHED POLLS 📬", description="\n\n".join(lines), color=discord.Color(PINK))
        embed.set_footer(text="Showing your 10 most recent polls • CUTIE ♡")
        await interaction.response.send_message(embed=embed, ephemeral=True)


class PollSettingsView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=180)
        self.guild_id = guild_id

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is required for Poll Settings. ♡", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Set Default Emojis", emoji="🌸", row=0)
    async def set_emojis(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(PollEmojiModal(self.guild_id))

    @discord.ui.button(label="Toggle Multiple Votes", emoji="☑️", row=0)
    async def toggle_multi(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = get_config(self.guild_id)
        value = 0 if cfg["multi_vote"] else 1
        update_config(self.guild_id, multi_vote=value)
        await animate_interaction_success(interaction, "Voting Mode Updated!", f"New polls allow **{'multiple choices' if value else 'one choice'}** per member. 🌸", PINK, "📊  ✧  ☑️  ✧  💗")

    @discord.ui.button(label="Toggle Anonymous Votes", emoji="🕊️", row=1)
    async def toggle_anonymous(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = get_config(self.guild_id)
        value = 0 if cfg["anonymous"] else 1
        update_config(self.guild_id, anonymous=value)
        await animate_interaction_success(interaction, "Poll Privacy Updated!", f"New polls are now **{'anonymous' if value else 'public'}**. 🌸", PINK, "🕊️  ✧  📊  ✧  💗")


class PollEmojiModal(discord.ui.Modal, title="🌸 CUTIE • Default Poll Emojis"):
    emojis = discord.ui.TextInput(label="Emoji list (comma-separated)", placeholder="📊, 🌸, 💗, ✨, 🎀", max_length=500)
    def __init__(self, guild_id: int):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        self.emojis.default = ", ".join(json.loads(get_config(guild_id)["emojis"]))

    async def on_submit(self, interaction: discord.Interaction):
        values = [item.strip() for item in self.emojis.value.split(",") if item.strip()]
        if not 2 <= len(values) <= MAX_OPTIONS:
            return await interaction.response.send_message("Set between 2 and 10 default emojis. ♡", ephemeral=True)
        for value in values:
            if not (CUSTOM_EMOJI_RE.fullmatch(value) or (len(value) <= 12 and not any(ch.isspace() for ch in value))):
                return await interaction.response.send_message(f"Invalid emoji: {value[:60]}. Use Unicode or a server custom emoji. ♡", ephemeral=True)
        update_config(self.guild_id, emojis=json.dumps(values))
        await animate_interaction_success(interaction, "Poll Emojis Saved! 🌸", f"Saved {len(values)} default option emojis.", PINK, "🌸  ✧  📊  ✧  💗")


def panel_embed(guild_id: int):
    cfg = get_config(guild_id)
    channel = f"<#{cfg['channel_id']}>" if cfg["channel_id"] else "Not set"
    emojis = ", ".join(json.loads(cfg["emojis"]))
    embed = discord.Embed(
        title="୨୧ CUTIE • POLL SYSTEM CONTROL CENTER ♡",
        description=(
            "Create beautiful server polls with custom questions, options, emoji choices and live vote results.\n\n"
            f"**Poll Channel:** {channel}\n"
            f"**Default Emojis:** {emojis}\n"
            f"**Voting Mode:** {'Multiple choices' if cfg['multi_vote'] else 'One choice'}\n"
            f"**Privacy:** {'Anonymous' if cfg['anonymous'] else 'Public'}\n\n"
            "Choose a channel above, then press **New Poll**. Settings save per server and remain after CUTIE restarts."
        ),
        color=discord.Color(PINK),
    )
    embed.set_footer(text="CUTIE Polls • Customized for your community ♡")
    return embed


def register_command(bot: commands.Bot):
    poll_group = app_commands.Group(name="poll", description="CUTIE customizable server poll system")

    @poll_group.command(name="system", description="Open CUTIE Poll System control panel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def system(interaction: discord.Interaction):
        await interaction.response.send_message(embed=panel_embed(interaction.guild_id), view=PollPanelView(interaction.guild_id), ephemeral=True)

    bot.tree.add_command(poll_group)
