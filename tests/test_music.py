"""Focused tests for CUTIE Music search matching and saved 24/7 mode."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord

import music


class MusicTests(unittest.TestCase):
    def test_exact_title_matching_accepts_name_and_version_words(self):
        self.assertTrue(music._query_match("Ranjha", "Ranjha - B Praak Official Video"))
        self.assertTrue(music._query_match("Ranjha DJ Remix", "Ranjha DJ Remix 2024"))
        self.assertFalse(music._query_match("Ranjha", "Random Punjabi Mix"))

    def test_mention_handler_ignores_non_music_mentions(self):
        message = MagicMock(spec=discord.Message)
        message.author.bot = False
        message.guild = MagicMock()
        message.content = "<@123> hello"
        message.mentions = []
        bot = MagicMock()
        bot.user.id = 123
        bot.user = MagicMock()
        bot.user.id = 123
        self.assertFalse(asyncio.run(music.handle_mention(message, bot)))

    def test_247_setting_persists_in_sqlite(self):
        temp = tempfile.TemporaryDirectory()
        old_path = music.DB_PATH
        music.DB_PATH = Path(temp.name) / "music.sqlite3"
        try:
            async def run():
                await music.setup(MagicMock(loop=asyncio.get_running_loop()))
                await music._save_247(99, True, 456)
                import aiosqlite
                async with aiosqlite.connect(music.DB_PATH) as db:
                    cur = await db.execute("SELECT enabled, voice_channel_id FROM cutie_music_247 WHERE guild_id=?", (99,))
                    return await cur.fetchone()
            self.assertEqual(asyncio.run(run()), (1, 456))
        finally:
            music.DB_PATH = old_path
            temp.cleanup()


if __name__ == "__main__":
    unittest.main()
