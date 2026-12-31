import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
DATA_DIR = Path(os.getenv("LOVE_DATA_DIR", os.getenv("CUTIE_DATA_DIR", "data"))).expanduser()
IMAGE_DIR = DATA_DIR / "guild_images"
DB_PATH = DATA_DIR / "cutie.sqlite3"

DEFAULT_TITLE = "A new star just joined! ✨"
DEFAULT_MESSAGE = "Welcome {user} to **{server}**! You are member #{count}. Make yourself at home! 🎀"
DEFAULT_COLOR = 0xF4A7C7
DEFAULT_FOOTER = "Welcome to our lovely community 🎀"
MAX_IMAGE_BYTES = 8 * 1024 * 1024
ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
