"""CUTIE Threat/Question system: per-guild channel, role and reaction setup."""
import asyncio
import logging
import re
import sqlite3

import discord
from discord import app_commands
from discord.ext import commands

from config import DB_PATH
from success_messages import animate_interaction_success

log = logging.getLogger("cutie.threat")
PINK = 0xF4B8D7
DEFAULT_REACTIONS = "💗, 🌸, ✨"


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


async def setup(bot: commands.Bot):
    with connect() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS cutie_threat_config (
                guild_id INTEGER PRIMARY KEY,
                question_channel_id INTEGER,
                question_post_channel_id INTEGER,
                thread_post_channel_id INTEGER,
                submit_role_id INTEGER,
                staff_role_id INTEGER,
                reaction_emojis TEXT NOT NULL DEFAULT '💗, 🌸, ✨',
                enabled INTEGER NOT NULL DEFAULT 1
            )
        """)
        con.commit()
    register_commands(bot)


def get_config(guild_id: int) -> dict:
    with connect() as con:
        row = con.execute("SELECT * FROM cutie_threat_config WHERE guild_id=?", (guild_id,)).fetchone()
        if row:
            return dict(row)
        con.execute("INSERT INTO cutie_threat_config(guild_id) VALUES(?)", (guild_id,))
        con.commit()
        return dict(con.execute("SELECT * FROM cutie_threat_config WHERE guild_id=?", (guild_id,)).fetchone())


def update_config(guild_id: int, **values):
    allowed = {"question_channel_id", "question_post_channel_id", "thread_post_channel_id",
               "submit_role_id", "staff_role_id", "reaction_emojis", "enabled"}
    values = {key: value for key, value in values.items() if key in allowed}
    if not values:
        return
    with connect() as con:
        con.execute("UPDATE cutie_threat_config SET " + ", ".join(f"{key}=?" for key in values) + " WHERE guild_id=?",
                    (*values.values(), guild_id))
        con.commit()


def _channel_line(label, channel_id):
    return f"**{label}:** <#{channel_id}>" if channel_id else f"**{label}:** Not set"


def panel_embed(guild_id):
    cfg = get_config(guild_id)
    description = "\n".join([
        "Configure question submissions, public question posts, discussion threads, roles and reaction emojis.",
        "Settings save automatically per server. Question Channel messages containing **?** are forwarded as plain text to Question Post Channel and get a ❓ reaction—no threads there. Messages without **?** are deleted and the author gets a 5-second reminder. Thread Post Channel keeps automatic discussion threads. **/threat ask** remains available for modal submissions.",
        "",
        _channel_line("Question Channel", cfg["question_channel_id"]),
        _channel_line("Question Post Channel", cfg["question_post_channel_id"]),
        _channel_line("Thread Post Channel", cfg["thread_post_channel_id"]),
        f"**Question Submit Role:** <@&{cfg['submit_role_id']}>" if cfg["submit_role_id"] else "**Question Submit Role:** Any member (admins can always manage)",
        f"**Threat Staff Role:** <@&{cfg['staff_role_id']}>" if cfg["staff_role_id"] else "**Threat Staff Role:** Not set",
        f"**Reaction Emojis:** {cfg['reaction_emojis']}",
        f"**Status:** {'Enabled' if cfg['enabled'] else 'Disabled'}",
    ])
    e = discord.Embed(title="୨୧ CUTIE • THREAT / QUESTION STUDIO ♡", description=description, color=discord.Color(PINK))
    e.set_footer(text="CUTIE • Threat & Questions • Settings persist after restart ♡")
    return e


class ConfigView(discord.ui.View):
    """Five selector rows only. Discord forbids mixing selects and buttons in a row."""
    def __init__(self, guild_id):
        super().__init__(timeout=600)
        self.guild_id = guild_id
        self.add_item(QuestionChannelSelect(guild_id, row=0))
        self.add_item(QuestionPostChannelSelect(guild_id, row=1))
        self.add_item(ThreadPostChannelSelect(guild_id, row=2))
        self.add_item(SubmitRoleSelect(guild_id, row=3))
        self.add_item(StaffRoleSelect(guild_id, row=4))

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is required for Threat setup. ♡", ephemeral=True)
            return False
        return True


class ActionView(discord.ui.View):
    """Action buttons live in their own view/message, never alongside select menus."""
    def __init__(self, guild_id):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is required for Threat setup. ♡", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Add / Edit Reaction Emojis", emoji="🌸", style=discord.ButtonStyle.primary, row=0)
    async def emoji_settings(self, i, button):
        await i.response.send_modal(EmojiModal(self.guild_id))

    @discord.ui.button(label="Enable / Disable", emoji="🔁", style=discord.ButtonStyle.secondary, row=1)
    async def toggle(self, i, button):
        cfg = get_config(self.guild_id)
        state = 0 if cfg["enabled"] else 1
        update_config(self.guild_id, enabled=state)
        if get_config(self.guild_id).get("enabled") != state:
            return await i.response.send_message("Threat / Questions status save couldn't be verified. Please retry 💗", ephemeral=True)
        status = "Enabled" if state else "Disabled"
        await animate_interaction_success(i, "Threat / Questions Updated!", f"Threat / Questions is now **{status}** for this server. ♡", PINK, "🔁  ✧  🛡️  ✧  💗")

    @discord.ui.button(label="Refresh Setup Panel", emoji="🔄", style=discord.ButtonStyle.secondary, row=2)
    async def refresh(self, i, button):
        await i.response.send_message(embed=panel_embed(self.guild_id), view=ConfigView(self.guild_id), ephemeral=True)


class BaseChannelSelect(discord.ui.ChannelSelect):
    config_key = ""
    label = ""
    def __init__(self, guild_id, row):
        self.guild_id = guild_id
        super().__init__(channel_types=[discord.ChannelType.text], placeholder=f"Choose {self.label}…",
                         min_values=1, max_values=1, row=row)
    async def callback(self, i):
        channel = self.values[0]
        update_config(self.guild_id, **{self.config_key: channel.id})
        if get_config(self.guild_id).get(self.config_key) != channel.id:
            return await i.response.send_message("Channel save couldn't be verified. Please retry 💗", ephemeral=True)
        await i.response.defer()
        await i.edit_original_response(embed=panel_embed(self.guild_id), view=self.view)
        await animate_interaction_success(i, "Question Channel Saved!", f"Saved {self.label}: {channel.mention} 📍", PINK, "📍  ✧  💗  ✧  🌸")


class QuestionChannelSelect(BaseChannelSelect):
    config_key, label = "question_channel_id", "Question Channel"


class QuestionPostChannelSelect(BaseChannelSelect):
    config_key, label = "question_post_channel_id", "Question Post Channel"


class ThreadPostChannelSelect(BaseChannelSelect):
    config_key, label = "thread_post_channel_id", "Thread Post Channel"


class BaseRoleSelect(discord.ui.RoleSelect):
    config_key = ""
    label = ""
    def __init__(self, guild_id, row):
        self.guild_id = guild_id
        super().__init__(placeholder=f"Choose {self.label}…", min_values=0, max_values=1, row=row)
    async def callback(self, i):
        role = self.values[0] if self.values else None
        value = role.id if role else None
        update_config(self.guild_id, **{self.config_key: value})
        if get_config(self.guild_id).get(self.config_key) != value:
            return await i.response.send_message("Role save couldn't be verified. Please retry 💗", ephemeral=True)
        await i.response.defer()
        await i.edit_original_response(embed=panel_embed(self.guild_id), view=self.view)
        await animate_interaction_success(i, "Threat Role Saved!", f"Saved {self.label}: {role.mention if role else 'No role'} 🛡️", PINK, "🛡️  ✧  💗  ✧  🌸")


class SubmitRoleSelect(BaseRoleSelect):
    config_key, label = "submit_role_id", "Question Submit Role"


class StaffRoleSelect(BaseRoleSelect):
    config_key, label = "staff_role_id", "Threat Staff Role"


class EmojiModal(discord.ui.Modal, title="🌸 CUTIE • Reaction Emojis"):
    emojis = discord.ui.TextInput(
        label="Emoji list (comma-separated)",
        placeholder="💗, 🌸, ✨ or custom server emojis",
        max_length=500,
        style=discord.TextStyle.paragraph,
    )
    def __init__(self, guild_id):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        self.emojis.default = get_config(guild_id)["reaction_emojis"]

    async def on_submit(self, i):
        values = [item.strip() for item in self.emojis.value.split(",") if item.strip()]
        if not values or len(values) > 20:
            return await i.response.send_message("Add between 1 and 20 comma-separated emojis. ♡", ephemeral=True)
        for value in values:
            if not (re.fullmatch(r"<a?:[A-Za-z0-9_]{2,32}:\d{15,22}>", value) or
                    (len(value) <= 12 and not any(ch.isspace() for ch in value))):
                return await i.response.send_message(f"Invalid emoji format: {value[:80]}. Use Unicode or a server custom emoji. ♡", ephemeral=True)
        update_config(self.guild_id, reaction_emojis=", ".join(values))
        await animate_interaction_success(i, "Reaction Emojis Saved!", f"Saved {len(values)} reaction emoji(s). They'll be added to new question posts. 🌸", PINK, "🌸  ✧  💗  ✧  ✨")


class QuestionModal(discord.ui.Modal, title="୨୧ CUTIE • Submit a Question"):
    question = discord.ui.TextInput(label="Your question", placeholder="Write a clear question for the server…",
                                    style=discord.TextStyle.paragraph, min_length=5, max_length=1800)
    def __init__(self, guild_id):
        super().__init__(timeout=240)
        self.guild_id = guild_id

    async def on_submit(self, i):
        cfg = get_config(self.guild_id)
        if not cfg["enabled"]:
            return await i.response.send_message("Threat / Questions is currently disabled by server staff. ♡", ephemeral=True)
        if cfg["question_channel_id"] and i.channel_id != cfg["question_channel_id"]:
            return await i.response.send_message(f"Please use <#{cfg['question_channel_id']}> to submit questions. ♡", ephemeral=True)
        if cfg["submit_role_id"] and isinstance(i.user, discord.Member):
            if not any(role.id == cfg["submit_role_id"] for role in i.user.roles) and not i.user.guild_permissions.manage_guild:
                return await i.response.send_message(f"You need <@&{cfg['submit_role_id']}> to submit questions. ♡", ephemeral=True)
        post_channel = i.guild.get_channel(cfg["question_post_channel_id"]) if cfg["question_post_channel_id"] else None
        thread_channel = i.guild.get_channel(cfg["thread_post_channel_id"]) if cfg["thread_post_channel_id"] else None
        if not isinstance(post_channel, discord.TextChannel) or not isinstance(thread_channel, discord.TextChannel):
            return await i.response.send_message("Setup is incomplete. Staff must choose Question Post and Thread Post channels with /threat setup. ♡", ephemeral=True)
        await i.response.defer(ephemeral=True, thinking=True)
        question_text = self.question.value.strip()
        card = discord.Embed(title="୨୧ Community Question ♡", description=question_text, color=discord.Color(PINK))
        card.add_field(name="Asked by", value=i.user.mention, inline=True)
        card.set_footer(text=f"CUTIE • Questions • User ID {i.user.id}")
        try:
            starter = await thread_channel.send(
                embed=discord.Embed(title="💬 Discussion thread", description=question_text[:4000], color=discord.Color(PINK)),
                allowed_mentions=discord.AllowedMentions.none(),
            )
            thread = await starter.create_thread(name=f"Question • {i.user.display_name}"[:100], auto_archive_duration=1440)
            card.add_field(name="Discussion", value=f"[Open thread]({thread.jump_url})", inline=False)
            published = await post_channel.send(embed=card, allowed_mentions=discord.AllowedMentions.none())
            for emoji in [item.strip() for item in cfg["reaction_emojis"].split(",") if item.strip()][:20]:
                try:
                    await published.add_reaction(emoji)
                except (discord.HTTPException, discord.InvalidArgument):
                    log.warning("Could not add configured Threat reaction %r in guild %s", emoji, i.guild_id)
            await i.followup.send(f"Your question was posted! 💗\nQuestion: {published.jump_url}\nDiscussion: {thread.jump_url}", ephemeral=True)
        except (discord.Forbidden, discord.HTTPException):
            log.exception("Threat question publishing failed for guild %s", i.guild_id)
            await i.followup.send("I couldn't publish this question. Check CUTIE's Send Messages, Embed Links, Create Public Threads and Send Messages in Threads permissions in both channels. ♡", ephemeral=True)




async def handle_message(message: discord.Message):
    """Forward question-mark messages from Question Channel; auto-thread only Thread Post Channel."""
    if message.guild is None or message.author.bot or message.webhook_id:
        return
    if not isinstance(message.channel, discord.TextChannel):
        return
    cfg = get_config(message.guild.id)
    if not cfg["enabled"] or message.type is not discord.MessageType.default:
        return
    content = message.content.strip()
    if not content and not message.attachments:
        return

    # Question intake is intentionally plain-text/no-thread: only explicit '?' questions qualify.
    if message.channel.id == cfg.get("question_channel_id") and "?" not in content:
        try:
            await message.delete()
            reminder = await message.channel.send(
                f"୨୧ **CUTIE • Question Reminder** ♡\n{message.author.mention} Please add a question mark **(?)** at the end of your question so it can be accepted. 💗",
                allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
            )
            await asyncio.sleep(5)
            await reminder.delete()
            log.info("Removed non-question message %s and sent 5-second reminder (guild %s)", message.id, message.guild.id)
        except (discord.Forbidden, discord.HTTPException):
            log.exception("Question Channel validation/reminder failed for message %s in guild %s", message.id, message.guild.id)
        return

    if message.channel.id == cfg.get("question_channel_id") and "?" in content:
        post_channel = message.guild.get_channel(cfg.get("question_post_channel_id")) if cfg.get("question_post_channel_id") else None
        if not isinstance(post_channel, discord.TextChannel):
            log.warning("Question Post Channel is not configured/available in guild %s", message.guild.id)
            return
        try:
            await message.add_reaction("❓")
            question_text = content
            if message.attachments:
                question_text += "\n" + "\n".join(attachment.url for attachment in message.attachments)
            await post_channel.send(
                f"❓ **Question**\n**Asked by:** {message.author.mention}\n{question_text}",
                allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
            )
            log.info("Forwarded question message %s to channel %s (guild %s)", message.id, post_channel.id, message.guild.id)
        except (discord.Forbidden, discord.HTTPException):
            log.exception("Question forwarding failed for message %s in guild %s", message.id, message.guild.id)
        return

    # Keep automatic discussion threads exclusively in the configured Thread Post Channel.
    if message.channel.id != cfg.get("thread_post_channel_id"):
        return
    title_source = content or "Shared attachment"
    title_source = re.sub(r"\\s+", " ", title_source)
    thread_name = f"Question • {title_source}"[:100]
    try:
        await message.create_thread(name=thread_name, auto_archive_duration=1440)
        log.info("Created automatic Threat thread for message %s in channel %s (guild %s)", message.id, message.channel.id, message.guild.id)
    except (discord.Forbidden, discord.HTTPException):
        log.exception("Automatic Threat thread creation failed for message %s in channel %s (guild %s)", message.id, message.channel.id, message.guild.id)

def register_commands(bot: commands.Bot):
    group = app_commands.Group(name="threat", description="CUTIE question and discussion thread tools")

    @group.command(name="setup", description="Open CUTIE Threat / Question configuration")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def threat_setup(i: discord.Interaction):
        get_config(i.guild_id)
        await i.response.send_message(embed=panel_embed(i.guild_id), view=ConfigView(i.guild_id), ephemeral=True)
        await i.followup.send("୨୧ **Threat Studio Actions** ♡\nEdit reaction emojis, enable/disable the feature, or refresh the configuration panel.", view=ActionView(i.guild_id), ephemeral=True)

    @group.command(name="ask", description="Submit a community question and create its discussion thread")
    @app_commands.guild_only()
    async def threat_ask(i: discord.Interaction):
        cfg = get_config(i.guild_id)
        if not cfg["enabled"]:
            return await i.response.send_message("Threat / Questions is disabled. ♡", ephemeral=True)
        if cfg["question_channel_id"] and i.channel_id != cfg["question_channel_id"]:
            return await i.response.send_message(f"Please use <#{cfg['question_channel_id']}> to submit questions. ♡", ephemeral=True)
        if cfg["submit_role_id"] and isinstance(i.user, discord.Member):
            if not any(role.id == cfg["submit_role_id"] for role in i.user.roles) and not i.user.guild_permissions.manage_guild:
                return await i.response.send_message(f"You need <@&{cfg['submit_role_id']}> to submit questions. ♡", ephemeral=True)
        await i.response.send_modal(QuestionModal(i.guild_id))

    bot.tree.add_command(group)
