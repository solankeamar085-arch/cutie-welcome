import inspect
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import discord
from discord.ext import commands

import anime_cards
import aiosqlite


class AnimeCollectionTests(unittest.TestCase):
    def test_six_hour_spawn_interval_is_exactly_21600_seconds(self):
        self.assertEqual(anime_cards.SPAWN_INTERVALS["6 hours"], 6 * 60 * 60)

    def test_enabled_guild_with_no_saved_next_spawn_is_due(self):
        self.assertTrue(anime_cards.is_spawn_due(0, 1000))

    def test_future_spawn_is_not_due(self):
        self.assertFalse(anime_cards.is_spawn_due(2000, 1000))

    def test_due_spawn_is_due(self):
        self.assertTrue(anime_cards.is_spawn_due(1000, 1000))

    def test_card_still_builds_when_artwork_api_returns_none(self):
        embed = anime_cards.build_spawn_embed("Anya Forger", "Spy x Family", None)
        self.assertIn("mysterious anime character appeared", embed.description)
        self.assertIn("artwork is temporarily unavailable", embed.description)
        self.assertNotIn("Anya Forger", embed.description)
        self.assertNotIn("Spy x Family", embed.description)
        self.assertIsNone(embed.image.url if embed.image else None)
        self.assertNotIn("\\n", embed.description)

    def test_artwork_card_keeps_mystery_character_layout(self):
        embed = anime_cards.build_spawn_embed("Gojo Satoru", "Jujutsu Kaisen", "https://example.com/gojo.png")
        self.assertIn("mysterious anime character appeared", embed.description)
        self.assertEqual(embed.image.url, "https://example.com/gojo.png")

    def test_collection_description_uses_real_newlines_and_counts(self):
        rows = [
            ("Gojo Satoru", "Jujutsu Kaisen", 2),
            ("Anya Forger", "Spy x Family", 1),
        ]
        description = anime_cards.format_member_collection(rows)
        self.assertIn("**Unique cards:** 2\n", description)
        self.assertIn("**Total cards owned:** 3\n\n", description)
        self.assertIn("🎴 **Gojo Satoru**", description)
        self.assertNotIn("\\n", description)

    def test_empty_collection_has_friendly_message(self):
        description = anime_cards.format_member_collection([])
        self.assertIn("**Unique cards:** 0", description)
        self.assertIn("**Total cards owned:** 0", description)
        self.assertIn("has not collected any anime cards yet", description)

    def test_prefix_collection_command_uses_expected_c_dot_name(self):
        bot = commands.Bot(command_prefix="C.", intents=discord.Intents.none())
        anime_cards.register_commands(bot)
        command = bot.get_command("collection")
        self.assertIsNotNone(command)
        self.assertIn("animecollection", command.aliases)
        self.assertIsNone(bot.get_command("c.collection"))


class AnimeLeaderboardPersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_init_db_adds_leaderboard_message_id_to_existing_config_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "anime-test.sqlite3"
            data_path = Path(tmp) / "data"
            with patch.object(anime_cards, "DB_PATH", db_path), patch.object(anime_cards, "DATA_DIR", data_path):
                async with aiosqlite.connect(db_path) as db:
                    await db.execute("""
                        CREATE TABLE anime_guild_config (
                            guild_id INTEGER PRIMARY KEY, spawn_channel_id INTEGER,
                            leaderboard_channel_id INTEGER, interval_seconds INTEGER NOT NULL DEFAULT 7200,
                            enabled INTEGER NOT NULL DEFAULT 0, next_spawn_at REAL NOT NULL DEFAULT 0
                        )
                    """)
                    await db.commit()
                await anime_cards.init_db()
                async with aiosqlite.connect(db_path) as db:
                    columns = await (await db.execute("PRAGMA table_info(anime_guild_config)")).fetchall()
                self.assertIn("leaderboard_message_id", {column[1] for column in columns})

    async def test_update_config_persists_leaderboard_message_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "anime-test.sqlite3"
            data_path = Path(tmp) / "data"
            with patch.object(anime_cards, "DB_PATH", db_path), patch.object(anime_cards, "DATA_DIR", data_path):
                await anime_cards.init_db()
                await anime_cards.update_config(4321, leaderboard_message_id=8765)
                cfg = await anime_cards.get_config(4321)
                self.assertEqual(cfg["leaderboard_message_id"], 8765)


class AnimeSchedulerRegressionTests(unittest.IsolatedAsyncioTestCase):
    def test_scheduler_accepts_existing_bot_and_setup_passes_it(self):
        # Prevent a future regression to "from bot import bot", which imports
        # the bot entrypoint a second time when hosting runs bot.py as __main__.
        self.assertEqual(list(inspect.signature(anime_cards.spawn_scheduler.coro).parameters), ["bot"])
        self.assertIn("spawn_scheduler.start(bot)", inspect.getsource(anime_cards.setup))
        self.assertNotIn("from bot import bot", inspect.getsource(anime_cards))


    async def test_loop_callback_waits_for_ready_then_runs_with_same_bot(self):
        class FakeBot:
            def __init__(self):
                self.ready = False

            async def wait_until_ready(self):
                self.ready = True

        fake_bot = FakeBot()
        called = []

        async def fake_run(bot):
            called.append((bot, fake_bot.ready))

        with patch.object(anime_cards, "run_spawn_scheduler", side_effect=fake_run):
            await anime_cards.spawn_scheduler.coro(fake_bot)

        self.assertEqual(called, [(fake_bot, True)])

    async def test_due_scheduler_passes_existing_bot_to_spawn(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "anime-test.sqlite3"
            with patch.object(anime_cards, "DB_PATH", db_path):
                async with aiosqlite.connect(db_path) as db:
                    await db.execute("""
                        CREATE TABLE anime_guild_config (
                            guild_id INTEGER PRIMARY KEY,
                            next_spawn_at REAL NOT NULL DEFAULT 0,
                            enabled INTEGER NOT NULL DEFAULT 0
                        )
                    """)
                    await db.execute(
                        "INSERT INTO anime_guild_config(guild_id,next_spawn_at,enabled) VALUES(?,?,?)",
                        (987654, 0, 1),
                    )
                    await db.commit()

                fake_bot = object()
                calls = []

                async def fake_spawn_card(bot, guild_id):
                    calls.append((bot, guild_id))
                    return True, "spawned"

                with patch.object(anime_cards, "spawn_card", side_effect=fake_spawn_card):
                    await anime_cards.run_spawn_scheduler(fake_bot, now=1000)

                self.assertEqual(calls, [(fake_bot, 987654)])


if __name__ == "__main__":
    unittest.main()
