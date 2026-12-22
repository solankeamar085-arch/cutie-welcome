import aiosqlite
from config import DB_PATH, DATA_DIR, DEFAULT_MESSAGE, DEFAULT_TITLE, DEFAULT_COLOR, DEFAULT_FOOTER

DEFAULTS = {
    "enabled": 1,
    "channel_id": None,
    "title": DEFAULT_TITLE,
    "message": DEFAULT_MESSAGE,
    "color": DEFAULT_COLOR,
    "footer": DEFAULT_FOOTER,
    "image_path": None,
    "goodbye_enabled": 0,
    "goodbye_channel_id": None,
}

async def init_db():
    """Create settings table and migrate older CUTIE databases safely."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS guild_settings (
                guild_id INTEGER PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 1,
                channel_id INTEGER,
                title TEXT NOT NULL DEFAULT 'A new star just joined! ✨',
                message TEXT NOT NULL,
                color INTEGER NOT NULL,
                footer TEXT NOT NULL,
                image_path TEXT,
                goodbye_enabled INTEGER NOT NULL DEFAULT 0,
                goodbye_channel_id INTEGER
            )
        """)
        cursor = await db.execute("PRAGMA table_info(guild_settings)")
        columns = {row[1] for row in await cursor.fetchall()}
        if "title" not in columns:
            await db.execute(
                "ALTER TABLE guild_settings ADD COLUMN title TEXT NOT NULL DEFAULT 'A new star just joined! ✨'"
            )
        await db.commit()

async def get_settings(guild_id: int) -> dict:
    """Return one server's settings, creating defaults the first time."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM guild_settings WHERE guild_id = ?", (guild_id,))
        row = await cursor.fetchone()
    if row is not None:
        values = dict(row)
        values.setdefault("title", DEFAULTS["title"])
        return values
    await save_settings(guild_id, DEFAULTS)
    return dict(DEFAULTS)

async def save_settings(guild_id: int, settings: dict):
    """Upsert settings for one Discord server only."""
    values = {**DEFAULTS, **settings}
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO guild_settings
                (guild_id, enabled, channel_id, title, message, color, footer, image_path,
                 goodbye_enabled, goodbye_channel_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                enabled=excluded.enabled,
                channel_id=excluded.channel_id,
                title=excluded.title,
                message=excluded.message,
                color=excluded.color,
                footer=excluded.footer,
                image_path=excluded.image_path,
                goodbye_enabled=excluded.goodbye_enabled,
                goodbye_channel_id=excluded.goodbye_channel_id
        """, (
            guild_id, values["enabled"], values["channel_id"], values["title"],
            values["message"], values["color"], values["footer"], values["image_path"],
            values["goodbye_enabled"], values["goodbye_channel_id"]
        ))
        await db.commit()
