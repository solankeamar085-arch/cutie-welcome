import aiosqlite
from config import DB_PATH, DATA_DIR, DEFAULT_MESSAGE, DEFAULT_TITLE, DEFAULT_COLOR, DEFAULT_FOOTER

DEFAULTS = {
    "enabled": 1, "channel_id": None, "title": DEFAULT_TITLE, "message": DEFAULT_MESSAGE,
    "color": DEFAULT_COLOR, "footer": DEFAULT_FOOTER, "image_path": None,
    "goodbye_enabled": 0, "goodbye_channel_id": None,
    "goodbye_title": "A member said goodbye 👋",
    "goodbye_message": "We will miss you, {user}! Take care 💗",
    "goodbye_footer": "See you again • {server}",
    "goodbye_color": 0xB9A7F4,
    "auto_member_enabled": 0, "auto_member_role_ids": "",
    "auto_bot_enabled": 0, "auto_bot_role_ids": "",
}

async def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS guild_settings (
                guild_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1,
                channel_id INTEGER, title TEXT NOT NULL DEFAULT 'Welcome!',
                message TEXT NOT NULL, color INTEGER NOT NULL, footer TEXT NOT NULL,
                image_path TEXT, goodbye_enabled INTEGER NOT NULL DEFAULT 0,
                goodbye_channel_id INTEGER, goodbye_title TEXT NOT NULL DEFAULT 'A member said goodbye 👋',
                goodbye_message TEXT NOT NULL DEFAULT 'We will miss you, {user}! Take care 💗',
                goodbye_footer TEXT NOT NULL DEFAULT 'See you again • {server}',
                goodbye_color INTEGER NOT NULL DEFAULT 12102132,
                auto_member_enabled INTEGER NOT NULL DEFAULT 0, auto_member_role_ids TEXT NOT NULL DEFAULT '',
                auto_bot_enabled INTEGER NOT NULL DEFAULT 0, auto_bot_role_ids TEXT NOT NULL DEFAULT ''
            )
        """)
        cur=await db.execute("PRAGMA table_info(guild_settings)")
        columns={row[1] for row in await cur.fetchall()}
        migrations={
            "title":"TEXT NOT NULL DEFAULT 'Welcome!'",
            "goodbye_title":"TEXT NOT NULL DEFAULT 'A member said goodbye 👋'",
            "goodbye_message":"TEXT NOT NULL DEFAULT 'We will miss you, {user}! Take care 💗'",
            "goodbye_footer":"TEXT NOT NULL DEFAULT 'See you again • {server}'",
            "goodbye_color":"INTEGER NOT NULL DEFAULT 12102132",
            "auto_member_enabled":"INTEGER NOT NULL DEFAULT 0",
            "auto_member_role_ids":"TEXT NOT NULL DEFAULT ''",
            "auto_bot_enabled":"INTEGER NOT NULL DEFAULT 0",
            "auto_bot_role_ids":"TEXT NOT NULL DEFAULT ''",
        }
        for name,definition in migrations.items():
            if name not in columns:
                await db.execute(f"ALTER TABLE guild_settings ADD COLUMN {name} {definition}")
        await db.commit()

async def get_settings(guild_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory=aiosqlite.Row
        cur=await db.execute("SELECT * FROM guild_settings WHERE guild_id = ?",(guild_id,))
        row=await cur.fetchone()
    if row:
        values=dict(row)
        for key,value in DEFAULTS.items(): values.setdefault(key,value)
        return values
    await save_settings(guild_id,DEFAULTS)
    return dict(DEFAULTS)

async def save_settings(guild_id: int, settings: dict):
    values={**DEFAULTS,**settings}
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO guild_settings
            (guild_id,enabled,channel_id,title,message,color,footer,image_path,
             goodbye_enabled,goodbye_channel_id,goodbye_title,goodbye_message,goodbye_footer,goodbye_color,
             auto_member_enabled,auto_member_role_ids,auto_bot_enabled,auto_bot_role_ids)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(guild_id) DO UPDATE SET
            enabled=excluded.enabled,channel_id=excluded.channel_id,title=excluded.title,
            message=excluded.message,color=excluded.color,footer=excluded.footer,
            image_path=excluded.image_path,goodbye_enabled=excluded.goodbye_enabled,
            goodbye_channel_id=excluded.goodbye_channel_id,goodbye_title=excluded.goodbye_title,
            goodbye_message=excluded.goodbye_message,goodbye_footer=excluded.goodbye_footer,
            goodbye_color=excluded.goodbye_color,auto_member_enabled=excluded.auto_member_enabled,
            auto_member_role_ids=excluded.auto_member_role_ids,auto_bot_enabled=excluded.auto_bot_enabled,
            auto_bot_role_ids=excluded.auto_bot_role_ids
        """,(guild_id,values["enabled"],values["channel_id"],values["title"],values["message"],
             values["color"],values["footer"],values["image_path"],values["goodbye_enabled"],
             values["goodbye_channel_id"],values["goodbye_title"],values["goodbye_message"],
             values["goodbye_footer"],values["goodbye_color"],values["auto_member_enabled"],
             values["auto_member_role_ids"],values["auto_bot_enabled"],values["auto_bot_role_ids"]))
        await db.commit()
