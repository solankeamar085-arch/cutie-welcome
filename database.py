import aiosqlite
from config import DB_PATH, DATA_DIR

DEFAULTS = {
    "enabled": 1,
    "channel_id": None,
    "message": "Welcome {user} to **{server}**! You are member #{count} 🎀",
    "color": 16033735,
    "footer": "Welcome to our lovely community 🎀",
    "image_path": None,
    "goodbye_enabled": 0,
    "goodbye_channel_id": None,
}

async def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS guild_settings (
                guild_id INTEGER PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 1,
                channel_id INTEGER,
                message TEXT NOT NULL,
                color INTEGER NOT NULL,
                footer TEXT NOT NULL,
                image_path TEXT,
                goodbye_enabled INTEGER NOT NULL DEFAULT 0,
                goodbye_channel_id INTEGER
            )
        """)
        await db.commit()

async def get_settings(guild_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM guild_settings WHERE guild_id = ?", (guild_id,))
        row = await cur.fetchone()
        if row:
            return dict(row)
        await save_settings(guild_id, DEFAULTS)
        cur = await db.execute("SELECT * FROM guild_settings WHERE guild_id = ?", (guild_id,))
        row = await cur.fetchone()
        return dict(row)

async def save_settings(guild_id: int, settings: dict):
    values = {**DEFAULTS, **settings}
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO guild_settings
            (guild_id, enabled, channel_id, message, color, footer, image_path, goodbye_enabled, goodbye_channel_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
              enabled=excluded.enabled, channel_id=excluded.channel_id,
              message=excluded.message, color=excluded.color, footer=excluded.footer,
              image_path=excluded.image_path, goodbye_enabled=excluded.goodbye_enabled,
              goodbye_channel_id=excluded.goodbye_channel_id
        """, (guild_id, values["enabled"], values["channel_id"], values["message"],
              values["color"], values["footer"], values["image_path"],
              values["goodbye_enabled"], values["goodbye_channel_id"]))
        await db.commit()
