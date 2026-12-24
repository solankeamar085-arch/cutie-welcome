import asyncio
import logging
import aiosqlite
import discord
from discord import app_commands
from config import DB_PATH

log = logging.getLogger("cutie.trigger")


async def setup(bot):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS custom_triggers (
        id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
        trigger_text TEXT NOT NULL, response_text TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '', color INTEGER NOT NULL DEFAULT 16039007,
        delete_after INTEGER NOT NULL DEFAULT 10, enabled INTEGER NOT NULL DEFAULT 1,
        UNIQUE(guild_id, trigger_text))""")
        cur = await db.execute("PRAGMA table_info(custom_triggers)")
        columns = {row[1] for row in await cur.fetchall()}
        for name, declaration in (("thumbnail_url", "TEXT NOT NULL DEFAULT ''"), ("banner_url", "TEXT NOT NULL DEFAULT ''"), ("banner_size", "TEXT NOT NULL DEFAULT 'wide'")):
            if name not in columns:
                await db.execute(f"ALTER TABLE custom_triggers ADD COLUMN {name} {declaration}")
        await db.commit()
    register_command(bot)


async def get_triggers(guild_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM custom_triggers WHERE guild_id=? ORDER BY id", (guild_id,))
        return [dict(x) for x in await cur.fetchall()]


async def get_trigger(trigger_id, guild_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM custom_triggers WHERE id=? AND guild_id=?", (trigger_id, guild_id))
        row = await cur.fetchone()
        return dict(row) if row else None


async def handle_message(message):
    if not message.guild or message.author.bot or not message.content:
        return
    for item in await get_triggers(message.guild.id):
        if not item["enabled"] or item["trigger_text"].casefold() not in message.content.casefold():
            continue
        embed = discord.Embed(title=item["title"] or None, description=item["response_text"][:4096],
                             color=discord.Color(item["color"]))
        if item.get("thumbnail_url"):
            embed.set_thumbnail(url=item["thumbnail_url"])
        if item.get("banner_url"):
            if item.get("banner_size", "wide") == "compact" and not item.get("thumbnail_url"):
                embed.set_thumbnail(url=item["banner_url"])
            else:
                embed.set_image(url=item["banner_url"])
        embed.set_footer(text="୨୧ CUTIE • Custom Trigger ♡")
        try:
            sent = await message.channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            seconds = int(item["delete_after"])
            if seconds:
                await asyncio.sleep(seconds)
                try:
                    await sent.delete()
                except (discord.NotFound, discord.Forbidden):
                    pass
        except discord.HTTPException:
            log.exception("Trigger response send failed")
        return


class TriggerModal(discord.ui.Modal, title="🌸 Trigger Customization"):
    phrase = discord.ui.TextInput(label="Trigger phrase", placeholder="hello", max_length=80)
    reply = discord.ui.TextInput(label="Custom response (message text)", style=discord.TextStyle.paragraph, max_length=2000)
    title_input = discord.ui.TextInput(label="Embed title (optional)", required=False, max_length=256)
    color_input = discord.ui.TextInput(label="Embed HEX color", default="#F4B8D7", max_length=7)
    timer_input = discord.ui.TextInput(label="Auto-delete seconds (0 = never)", default="10", max_length=5)

    def __init__(self, guild_id, existing=None):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        self.existing = existing
        if existing:
            self.phrase.default = existing["trigger_text"]
            self.reply.default = existing["response_text"]
            self.title_input.default = existing["title"]
            self.color_input.default = f"#{existing['color']:06X}"
            self.timer_input.default = str(existing["delete_after"])

    async def on_submit(self, interaction):
        phrase, reply = self.phrase.value.strip(), self.reply.value.strip()
        raw = self.color_input.value.strip().lstrip("#")
        try:
            if not phrase or not reply:
                raise ValueError("Trigger phrase and response are required.")
            if len(raw) != 6 or any(c not in "0123456789abcdefABCDEF" for c in raw):
                raise ValueError("Color must be HEX, like #F4B8D7.")
            seconds = int(self.timer_input.value.strip())
            if seconds < 0 or seconds > 86400:
                raise ValueError("Timer range is 0–86400 seconds.")
        except ValueError as e:
            return await interaction.response.send_message(f"⚠️ {e}", ephemeral=True)

        async with aiosqlite.connect(DB_PATH) as db:
            if self.existing:
                await db.execute("""UPDATE custom_triggers SET trigger_text=?, response_text=?, title=?,
                    color=?, delete_after=? WHERE id=? AND guild_id=?""",
                    (phrase, reply, self.title_input.value.strip(), int(raw, 16), seconds,
                     self.existing["id"], self.guild_id))
            else:
                await db.execute("""INSERT INTO custom_triggers(guild_id,trigger_text,response_text,title,color,delete_after)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(guild_id,trigger_text) DO UPDATE SET
                    response_text=excluded.response_text,title=excluded.title,color=excluded.color,
                    delete_after=excluded.delete_after,enabled=1""",
                    (self.guild_id, phrase, reply, self.title_input.value.strip(), int(raw, 16), seconds))
            await db.commit()
        await interaction.response.send_message("🌸 Saving your trigger…", ephemeral=True)
        await asyncio.sleep(0.35)
        await interaction.edit_original_response(content="💗 Saving settings…")
        await asyncio.sleep(0.35)
        success = discord.Embed(
            title="✨ Trigger Saved Successfully! ♡",
            description=(
                f"୨୧ **Phrase:** {discord.utils.escape_markdown(phrase)}\n"
                f"🎀 **Auto-delete:** {'Never' if seconds == 0 else f'{seconds} seconds'}\n"
                f"🎨 **Embed color:** #{int(raw, 16):06X}\n\n"
                "Your custom reply is ready to use!"
            ),
            color=discord.Color(int(raw, 16)),
        )
        success.set_footer(text="୨୧ CUTIE • Trigger Studio ♡")
        await interaction.edit_original_response(content="🌸 💗 ✨", embed=success, view=TriggerSuccessView(self.guild_id))



class TriggerImagesModal(discord.ui.Modal, title="🎀 Thumbnail & Banner Setup"):
    thumbnail_input = discord.ui.TextInput(label="Thumbnail attachment URL (optional)", required=False, max_length=500)
    banner_input = discord.ui.TextInput(label="Banner attachment URL (optional)", required=False, max_length=500)
    size_input = discord.ui.TextInput(label="Banner size: wide or compact", default="wide", max_length=7)

    def __init__(self, guild_id, trigger_id):
        super().__init__(timeout=180)
        self.guild_id, self.trigger_id = guild_id, trigger_id

    async def on_submit(self, interaction):
        return await interaction.response.send_message(
            "📤 Upload image files in the message below, then press Save Images 🌸",
            view=TriggerImageUploadView(self.guild_id, self.trigger_id,
                self.thumbnail_input.value.strip(), self.banner_input.value.strip(),
                self.size_input.value.strip().casefold()), ephemeral=True)


class TriggerImageUploadView(discord.ui.View):
    def __init__(self, guild_id, trigger_id, thumb_url="", banner_url="", size="wide"):
        super().__init__(timeout=300)
        self.guild_id, self.trigger_id = guild_id, trigger_id
        self.thumb_url, self.banner_url = thumb_url, banner_url
        self.size = size if size in ("wide", "compact") else "wide"
        self.thumbnail_file = None
        self.banner_file = None

    async def interaction_check(self, interaction):
        if interaction.guild_id != self.guild_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is needed 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Upload Thumbnail", emoji="🖼️", style=discord.ButtonStyle.secondary)
    async def upload_thumb(self, interaction, button):
        await interaction.response.send_message("Thumbnail upload: apni image file attach karke is message par reply karo, phir yahan image ka attachment select nahi ho sakta. Use **Save Images** ke baad panel se direct upload flow kholna hoga.", ephemeral=True)

    @discord.ui.button(label="Upload Banner", emoji="🎀", style=discord.ButtonStyle.secondary)
    async def upload_banner(self, interaction, button):
        await interaction.response.send_message("Banner upload: apni image file attach karke is message par reply karo, phir yahan image ka attachment select nahi ho sakta. Use **Save Images** ke baad panel se direct upload flow kholna hoga.", ephemeral=True)

    @discord.ui.button(label="Save Images", emoji="💗", style=discord.ButtonStyle.success)
    async def save(self, interaction, button):
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute("UPDATE custom_triggers SET thumbnail_url=?, banner_url=?, banner_size=? WHERE id=? AND guild_id=?",
                                   (self.thumb_url, self.banner_url, self.size, self.trigger_id, self.guild_id))
            await db.commit()
        await interaction.response.edit_message(content="Images settings saved 🌸" if cur.rowcount else "Trigger not found.", view=None)


class TriggerSuccessView(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=120)
        self.guild_id = guild_id

    @discord.ui.button(label="Add Another Trigger", emoji="➕", style=discord.ButtonStyle.primary)
    async def add_another(self, interaction, button):
        if not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Manage Server permission is needed 💗", ephemeral=True)
        await interaction.response.send_modal(TriggerModal(self.guild_id))

    @discord.ui.button(label="Open Management Panel", emoji="🎀", style=discord.ButtonStyle.secondary)
    async def manage(self, interaction, button):
        if not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Manage Server permission is needed 💗", ephemeral=True)
        rows = await get_triggers(self.guild_id)
        await interaction.response.send_message(embed=panel_embed(rows), view=TriggerPanel(self.guild_id, rows), ephemeral=True)


class TriggerPicker(discord.ui.Select):
    def __init__(self, rows):
        options = [
            discord.SelectOption(
                label=(r["trigger_text"][:100] or "Trigger"),
                description=("ON" if r["enabled"] else "OFF") + " • " +
                            ("Never delete" if r["delete_after"] == 0 else f'{r["delete_after"]}s timer'),
                value=str(r["id"]),
                default=False
            ) for r in rows[:25]
        ]
        super().__init__(placeholder="Choose a trigger to manage…", min_values=1, max_values=1, options=options)

    async def callback(self, interaction):
        self.view.selected_id = int(self.values[0])
        row = await get_trigger(self.view.selected_id, interaction.guild_id)
        if row:
            await interaction.response.send_message(
                f"Selected **{discord.utils.escape_markdown(row['trigger_text'])}**. Use Edit, Enable/Disable or Delete below.",
                ephemeral=True)
        else:
            await interaction.response.send_message("Trigger not found.", ephemeral=True)


class TriggerPanel(discord.ui.View):
    def __init__(self, guild_id, rows):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.selected_id = None
        if rows:
            self.add_item(TriggerPicker(rows))

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is needed 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Add New Trigger", emoji="✨", style=discord.ButtonStyle.primary, row=1)
    async def create(self, i, b):
        await i.response.send_modal(TriggerModal(self.guild_id))

    @discord.ui.button(label="Customize Selected / Add New", emoji="🎨", style=discord.ButtonStyle.secondary, row=1)
    async def edit(self, i, b):
        row = await get_trigger(self.selected_id, self.guild_id) if self.selected_id else None
        await i.response.send_modal(TriggerModal(self.guild_id, row))

    @discord.ui.button(label="Enable / Disable", emoji="🔁", style=discord.ButtonStyle.secondary, row=1)
    async def toggle(self, i, b):
        if not self.selected_id:
            return await i.response.send_message("First choose a trigger from the dropdown 🌸", ephemeral=True)
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute("SELECT enabled,trigger_text FROM custom_triggers WHERE id=? AND guild_id=?",
                                   (self.selected_id, self.guild_id))
            row = await cur.fetchone()
            if not row:
                return await i.response.send_message("Trigger not found.", ephemeral=True)
            new_state = 0 if row[0] else 1
            await db.execute("UPDATE custom_triggers SET enabled=? WHERE id=? AND guild_id=?",
                             (new_state, self.selected_id, self.guild_id))
            await db.commit()
        await i.response.send_message(f"🔁 **{discord.utils.escape_markdown(row[1])}** is now {'ON' if new_state else 'OFF'}.", ephemeral=True)

    @discord.ui.button(label="Delete Selected", emoji="🗑️", style=discord.ButtonStyle.danger, row=1)
    async def delete(self, i, b):
        if not self.selected_id:
            return await i.response.send_message("First choose a trigger from the dropdown 🌸", ephemeral=True)
        row = await get_trigger(self.selected_id, self.guild_id)
        if not row:
            return await i.response.send_message("Trigger not found.", ephemeral=True)
        await i.response.send_message(
            f"Delete trigger **{discord.utils.escape_markdown(row['trigger_text'])}**?",
            view=DeleteConfirm(self.guild_id, self.selected_id), ephemeral=True)


    @discord.ui.button(label="Thumbnail / Banner", emoji="🖼️", style=discord.ButtonStyle.primary, row=2)
    async def images(self, i, b):
        if not self.selected_id:
            return await i.response.send_message("Pehle dropdown se trigger select karo 🌸", ephemeral=True)
        row = await get_trigger(self.selected_id, self.guild_id)
        if not row:
            return await i.response.send_message("Trigger nahi mila. Panel refresh karo.", ephemeral=True)
        modal = TriggerImagesModal(self.guild_id, self.selected_id)
        modal.thumbnail_input.default = row.get("thumbnail_url", "")
        modal.banner_input.default = row.get("banner_url", "")
        modal.size_input.default = row.get("banner_size", "wide")
        await i.response.send_modal(modal)

    @discord.ui.button(label="Refresh Panel", emoji="🔄", style=discord.ButtonStyle.success, row=2)
    async def refresh(self, i, b):
        rows = await get_triggers(self.guild_id)
        e = panel_embed(rows)
        await i.response.edit_message(embed=e, view=TriggerPanel(self.guild_id, rows))


class DeleteConfirm(discord.ui.View):
    def __init__(self, guild_id, trigger_id):
        super().__init__(timeout=60)
        self.guild_id, self.trigger_id = guild_id, trigger_id

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is needed 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Confirm Delete", style=discord.ButtonStyle.danger, emoji="🗑️")
    async def confirm(self, i, b):
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute("DELETE FROM custom_triggers WHERE id=? AND guild_id=?",
                                   (self.trigger_id, self.guild_id))
            await db.commit()
        await i.response.edit_message(content="🗑️ Trigger deleted." if cur.rowcount else "Trigger already removed.",
                                     view=None)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, i, b):
        await i.response.edit_message(content="Delete cancelled 🌸", view=None)


def panel_embed(rows):
    e = discord.Embed(
        title="୨୧ CUTIE • TRIGGER STUDIO ♡",
        description=(
            "Create custom phrase replies and manage them from this panel.\n\n"
            "✨ Add New • 🎨 Customize • 🖼️ Thumbnail/Banner • 🔁 Enable/Disable • 🗑️ Delete • 🔄 Refresh\n"
            "⏱️ Auto-delete timer in seconds (0 = never; max 24 hours).\n"
            "Match is case-insensitive and checks if the phrase appears in a message. Bot messages ignored."
        ),
        color=discord.Color(0xF4B8D7))
    e.add_field(name="Saved triggers", value=str(len(rows)), inline=True)
    e.add_field(name="Active", value=str(sum(1 for x in rows if x["enabled"])), inline=True)
    if rows:
        e.add_field(name="Current triggers", value="\n".join(
            f"• {'🟢' if x['enabled'] else '⚪'} **{discord.utils.escape_markdown(x['trigger_text'])}** — "
            f"{'Never' if x['delete_after']==0 else str(x['delete_after'])+'s'}"
            for x in rows[:10]), inline=False)
    e.set_footer(text="୨୧ CUTIE • Custom replies made cute ♡")
    return e


def register_command(bot):
    @bot.tree.command(name="trigger", description="Open CUTIE custom trigger and management panel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def trigger_command(i):
        rows = await get_triggers(i.guild_id)
        await i.response.send_message(embed=panel_embed(rows), view=TriggerPanel(i.guild_id, rows), ephemeral=True)
