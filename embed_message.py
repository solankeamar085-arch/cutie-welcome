import logging
import re
import sqlite3
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from config import DATA_DIR, DB_PATH

log = logging.getLogger("cutie.embedmessage")
DB = Path(DB_PATH)
EMBED_DIR = Path(DATA_DIR) / "embed_banners"
ACCENT = 0xECA9D2
MAX_IMAGE_BYTES = 8 * 1024 * 1024
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with connect() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS cutie_custom_embeds (
            guild_id INTEGER PRIMARY KEY, title TEXT NOT NULL DEFAULT 'Server Information',
            description TEXT NOT NULL DEFAULT 'Welcome to our community!',
            color INTEGER NOT NULL DEFAULT 15445975, author TEXT DEFAULT '',
            footer TEXT DEFAULT '', fields TEXT DEFAULT '', banner_path TEXT DEFAULT '',
            banner_url TEXT DEFAULT '', channel_id INTEGER, yes_label TEXT NOT NULL DEFAULT 'Yes',
            no_label TEXT NOT NULL DEFAULT 'No', yes_role_id INTEGER, no_role_id INTEGER,
            button_enabled INTEGER NOT NULL DEFAULT 1, updated_by INTEGER)""")
        con.execute("""CREATE TABLE IF NOT EXISTS cutie_embed_responses (
            guild_id INTEGER NOT NULL, message_id INTEGER NOT NULL, member_id INTEGER NOT NULL,
            choice TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(guild_id,message_id,member_id))""")



def config(guild_id: int):
    init_db()
    with connect() as con:
        row = con.execute("SELECT * FROM cutie_custom_embeds WHERE guild_id=?", (guild_id,)).fetchone()
        if row:
            return dict(row)
        con.execute("INSERT OR IGNORE INTO cutie_custom_embeds(guild_id) VALUES(?)", (guild_id,))
        row = con.execute("SELECT * FROM cutie_custom_embeds WHERE guild_id=?", (guild_id,)).fetchone()
        return dict(row)


def save(guild_id: int, **values):
    allowed = {"title", "description", "color", "author", "footer", "fields", "banner_path",
               "banner_url", "channel_id", "yes_label", "no_label", "yes_role_id",
               "no_role_id", "button_enabled", "updated_by"}
    updates = {k: v for k, v in values.items() if k in allowed}
    if not updates:
        return
    with connect() as con:
        con.execute("INSERT OR IGNORE INTO cutie_custom_embeds(guild_id) VALUES(?)", (guild_id,))
        query = ", ".join(f"{key}=?" for key in updates)
        con.execute(f"UPDATE cutie_custom_embeds SET {query} WHERE guild_id=?",
                    (*updates.values(), guild_id))


async def setup(bot: commands.Bot):
    init_db()
    bot.add_view(EmbedResponseView())
