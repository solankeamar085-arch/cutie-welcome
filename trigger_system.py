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
        await db.commit()
    register_command(bot)

async def get_triggers(guild_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM custom_triggers WHERE guild_id=? ORDER BY id", (guild_id,))
        return [dict(x) for x in await cur.fetchall()]

async def handle_message(message):
    if not message.guild or message.author.bot or not message.content:
        return
    for item in await get_triggers(message.guild.id):
        if not item["enabled"] or item["trigger_text"].casefold() not in message.content.casefold():
            continue
        embed = discord.Embed(title=item["title"] or None, description=item["response_text"][:4096],
                             color=discord.Color(item["color"]), timestamp=discord.utils.utcnow())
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

class TriggerModal(discord.ui.Modal, title="🌸 Create / Edit Trigger"):
    phrase = discord.ui.TextInput(label="Trigger phrase", placeholder="hello", max_length=80)
    reply = discord.ui.TextInput(label="Custom response", style=discord.TextStyle.paragraph, max_length=2000)
    title = discord.ui.TextInput(label="Embed title (optional)", required=False, max_length=256)
    color = discord.ui.TextInput(label="HEX color", default="#F4B8D7", max_length=7)
    timer = discord.ui.TextInput(label="Auto-delete seconds (0 = never)", default="10", max_length=5)
    def __init__(self, guild_id):
        super().__init__(timeout=180); self.guild_id = guild_id
    async def on_submit(self, interaction):
        phrase, reply = self.phrase.value.strip(), self.reply.value.strip()
        raw = self.color.value.strip().lstrip("#")
        try:
            if not phrase or not reply: raise ValueError("Trigger phrase and response are required.")
            if len(raw) != 6 or any(c not in "0123456789abcdefABCDEF" for c in raw): raise ValueError("Color must be HEX, like #F4B8D7.")
            seconds = int(self.timer.value)
            if seconds < 0 or seconds > 86400: raise ValueError("Timer range is 0–86400 seconds.")
        except ValueError as e:
            return await interaction.response.send_message(f"⚠️ {e}", ephemeral=True)
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("""INSERT INTO custom_triggers(guild_id,trigger_text,response_text,title,color,delete_after)
            VALUES(?,?,?,?,?,?) ON CONFLICT(guild_id,trigger_text) DO UPDATE SET response_text=excluded.response_text,
            title=excluded.title,color=excluded.color,delete_after=excluded.delete_after,enabled=1""",
            (self.guild_id, phrase, reply, self.title.value.strip(), int(raw,16), seconds))
            await db.commit()
        await interaction.response.send_message(f"🌷 Trigger **{discord.utils.escape_markdown(phrase)}** saved! Timer: **{'Never' if seconds == 0 else f'{seconds}s'}**. Case-insensitive contains matching is enabled.", ephemeral=True)

class DeleteModal(discord.ui.Modal, title="🗑️ Delete Trigger"):
    phrase = discord.ui.TextInput(label="Exact trigger phrase to delete", max_length=80)
    def __init__(self, guild_id):
        super().__init__(timeout=120); self.guild_id = guild_id
    async def on_submit(self, interaction):
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute("DELETE FROM custom_triggers WHERE guild_id=? AND trigger_text=? COLLATE NOCASE", (self.guild_id,self.phrase.value.strip()))
            await db.commit()
        await interaction.response.send_message("🗑️ Trigger deleted." if cur.rowcount else "Trigger not found. Check the exact phrase in the list.", ephemeral=True)

class TriggerPanel(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=300); self.guild_id = guild_id
    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is needed 💗", ephemeral=True); return False
        return True
    @discord.ui.button(label="Create / Edit", emoji="✨", style=discord.ButtonStyle.primary)
    async def create(self, i, b): await i.response.send_modal(TriggerModal(self.guild_id))
    @discord.ui.button(label="View Triggers", emoji="📋", style=discord.ButtonStyle.secondary)
    async def view(self, i, b):
        rows = await get_triggers(self.guild_id)
        if not rows: return await i.response.send_message("No triggers saved yet 🌸", ephemeral=True)
        lines = [f"• **{discord.utils.escape_markdown(x['trigger_text'])}** — {'ON' if x['enabled'] else 'OFF'} · {'Never delete' if x['delete_after']==0 else str(x['delete_after'])+'s timer'}" for x in rows[:25]]
        e = discord.Embed(title="୨୧ CUTIE • Trigger List", description="\n".join(lines), color=discord.Color(0xF4B8D7))
        e.set_footer(text="Create/Edit using the same phrase to update it.")
        await i.response.send_message(embed=e, ephemeral=True)
    @discord.ui.button(label="Delete Trigger", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def delete(self, i, b): await i.response.send_modal(DeleteModal(self.guild_id))

def register_command(bot):
    @bot.tree.command(name="trigger", description="Open CUTIE custom trigger and response timer panel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def trigger_command(i):
        rows = await get_triggers(i.guild_id)
        e = discord.Embed(title="୨୧ CUTIE • TRIGGER STUDIO ♡",
            description="Create custom phrase responses with a cute embed, HEX color and auto-delete timer.\n\n✨ Create/Edit • 📋 View saved triggers • 🗑️ Delete\n⏱️ Timer presets: 5s, 10s, 30s, 1m, 5m or never (enter seconds in form).\nMatching: case-insensitive contains • Bot messages ignored.",
            color=discord.Color(0xF4B8D7))
        e.add_field(name="Saved triggers", value=str(len(rows)))
        e.set_footer(text="୨୧ CUTIE • Custom replies made cute ♡")
        await i.response.send_message(embed=e, view=TriggerPanel(i.guild_id), ephemeral=True)
