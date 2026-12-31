import asyncio
import inspect
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import discord
from discord.ext import commands

import anime_cards
import aiosqlite


class AnimeCollectionTests(unittest.TestCase):
    def test_unset_channel_setting_shows_setup_hint(self):
        self.assertEqual(anime_cards.format_channel_setting(None), "Not set • choose Set Channels")

    def test_configured_channel_setting_uses_channel_mention(self):
        self.assertEqual(anime_cards.format_channel_setting(123456), "<#123456>")

    def test_six_hour_spawn_interval_is_exactly_21600_seconds(self):
        self.assertEqual(anime_cards.SPAWN_INTERVALS["6 hours"], 6 * 60 * 60)

    def test_character_roster_is_expanded_and_unique(self):
        names = [name.casefold().strip() for name, _series in anime_cards.CHARACTERS]
        self.assertGreaterEqual(len(anime_cards.CHARACTERS), 100)
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(name and series for name, series in anime_cards.CHARACTERS))

    def test_collection_description_stays_under_discord_embed_limit(self):
        rows = [("Character " + "X" * 90, "Anime Series " + "Y" * 90, 1) for _ in range(50)]
        description = anime_cards.format_member_collection(rows)
        self.assertLessEqual(len(description), 3500)
        self.assertIn("Unique cards:** 50", description)
        self.assertIn("showing", description)

    def test_test_spawn_does_not_advance_automatic_schedule(self):
        source = inspect.getsource(anime_cards._spawn_card_locked)
        self.assertIn("if not test:", source)
        self.assertIn("UPDATE anime_guild_config SET next_spawn_at=?", source)
        self.assertIn("return True, f\"Test card posted in {channel.mention}.\"", source)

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
        bot = commands.Bot(command_prefix="L.", intents=discord.Intents.none())
        anime_cards.register_commands(bot)
        command = bot.get_command("collection")
        self.assertIsNotNone(command)
        self.assertIn("animecollection", command.aliases)
        self.assertIsNone(bot.get_command("c.collection"))


class AnimePersistenceRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_init_db_migrates_old_config_and_claim_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "anime-test.sqlite3"
            data_path = Path(tmp) / "data"
            with patch.object(anime_cards, "DB_PATH", db_path), patch.object(anime_cards, "DATA_DIR", data_path):
                async with aiosqlite.connect(db_path) as db:
                    await db.execute("""CREATE TABLE anime_guild_config (
                        guild_id INTEGER PRIMARY KEY, spawn_channel_id INTEGER,
                        leaderboard_channel_id INTEGER, interval_seconds INTEGER NOT NULL DEFAULT 7200,
                        enabled INTEGER NOT NULL DEFAULT 0, next_spawn_at REAL NOT NULL DEFAULT 0
                    )""")
                    await db.commit()
                await anime_cards.init_db()
                async with aiosqlite.connect(db_path) as db:
                    columns = await (await db.execute("PRAGMA table_info(anime_guild_config)")).fetchall()
                    claim_table = await (await db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name='anime_spawn_claims'"
                    )).fetchone()
                self.assertIn("leaderboard_message_id", {column[1] for column in columns})
                self.assertIn("catch_log_channel_id", {column[1] for column in columns})
                self.assertIn("weekly_leaderboard_channel_id", {column[1] for column in columns})
                self.assertIn("weekly_leaderboard_next_at", {column[1] for column in columns})
                self.assertIsNotNone(claim_table)

    async def test_spawn_claim_primary_key_blocks_same_member_same_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "claims.sqlite3"
            async with aiosqlite.connect(db_path) as db:
                await db.execute("""CREATE TABLE anime_spawn_claims (
                    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL, claimed_at REAL NOT NULL,
                    PRIMARY KEY(guild_id,user_id,message_id)
                )""")
                await db.execute("INSERT INTO anime_spawn_claims VALUES(?,?,?,?)", (1,2,3,10))
                with self.assertRaises(aiosqlite.IntegrityError):
                    await db.execute("INSERT INTO anime_spawn_claims VALUES(?,?,?,?)", (1,2,3,11))
                await db.execute("INSERT INTO anime_spawn_claims VALUES(?,?,?,?)", (1,2,4,12))
                await db.commit()

class AnimeSpawnConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_spawn_calls_for_same_guild_are_serialized(self):
        active = 0
        maximum_active = 0
        calls = 0

        async def fake_spawn(bot, guild_id, test=False):
            nonlocal active, maximum_active, calls
            active += 1
            calls += 1
            maximum_active = max(maximum_active, active)
            await asyncio.sleep(0.01)
            active -= 1
            return True, "spawned"

        with patch.object(anime_cards, "_spawn_card_locked", side_effect=fake_spawn):
            await asyncio.gather(
                anime_cards.spawn_card(object(), 12345),
                anime_cards.spawn_card(object(), 12345, test=True),
            )

        self.assertEqual(calls, 2)
        self.assertEqual(maximum_active, 1)


class AnimePanelSuccessFeedbackTests(unittest.TestCase):
    def test_test_spawn_uses_animated_success_only_when_post_succeeds(self):
        source = inspect.getsource(anime_cards.AnimePanelView.test_spawn)
        self.assertIn("animate_interaction_success", source)
        self.assertIn("if ok:", source)
        self.assertIn("followup.send(msg, ephemeral=True)", source)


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

    async def test_scheduler_logs_pass_error_and_returns_for_next_tick(self):
        class FakeBot:
            async def wait_until_ready(self):
                return None
        with patch.object(anime_cards, "run_spawn_scheduler", side_effect=RuntimeError("temporary")):
            await anime_cards.spawn_scheduler.coro(FakeBot())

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

                # The scheduler now queries weekly leaderboard columns too.
                # Run the real migration after creating this legacy config schema.
                await anime_cards.init_db()

                fake_bot = object()
                calls = []

                async def fake_spawn_card(bot, guild_id):
                    calls.append((bot, guild_id))
                    return True, "spawned"

                with patch.object(anime_cards, "spawn_card", side_effect=fake_spawn_card):
                    await anime_cards.run_spawn_scheduler(fake_bot, now=1000)

                self.assertEqual(calls, [(fake_bot, 987654)])


class AnimeSpawnAtomicScheduleTests(unittest.IsolatedAsyncioTestCase):
    async def test_schedule_write_failure_rolls_back_and_deletes_posted_card(self):
        class FakeMessage:
            id = 12345

            def __init__(self):
                from unittest.mock import AsyncMock
                self.delete = AsyncMock()

        class FakeChannel:
            id = 67890
            mention = "<#67890>"

            def __init__(self):
                self.message = FakeMessage()

            async def send(self, **kwargs):
                return self.message

        class FakeBot:
            def __init__(self, channel):
                self.channel = channel

            def get_channel(self, channel_id):
                return self.channel

        class FakeDatabase:
            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, traceback):
                return False

            async def execute(self, query, *args, **kwargs):
                if "UPDATE anime_guild_config SET next_spawn_at" in query:
                    raise aiosqlite.OperationalError("simulated schedule write failure")
                return None

            async def commit(self):
                self.fail("Commit should not happen after schedule write fails")

        channel = FakeChannel()
        cfg = {"spawn_channel_id": channel.id, "interval_seconds": 3600}

        with patch.object(anime_cards.discord, "TextChannel", FakeChannel), \
             patch.object(anime_cards, "get_config", return_value=cfg), \
             patch.object(anime_cards, "fetch_character_art", return_value=None), \
             patch.object(anime_cards.aiosqlite, "connect", return_value=FakeDatabase()):
            ok, feedback = await anime_cards.spawn_card(FakeBot(channel), 987654)

        self.assertFalse(ok)
        self.assertIn("couldn't be saved", feedback)
        channel.message.delete.assert_awaited_once()

    async def test_active_spawn_and_next_schedule_share_one_commit(self):
        class FakeMessage:
            id = 12345

            async def delete(self):
                return None

        class FakeChannel:
            id = 67890
            mention = "<#67890>"

            async def send(self, **kwargs):
                return FakeMessage()

        class FakeBot:
            def get_channel(self, channel_id):
                return channel

        class FakeDatabase:
            def __init__(self):
                self.statements = []
                self.commits = 0

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, traceback):
                return False

            async def execute(self, query, *args, **kwargs):
                self.statements.append(query)
                return None

            async def commit(self):
                self.commits += 1

        channel = FakeChannel()
        fake_db = FakeDatabase()
        cfg = {"spawn_channel_id": channel.id, "interval_seconds": 3600}

        with patch.object(anime_cards.discord, "TextChannel", FakeChannel), \
             patch.object(anime_cards, "get_config", return_value=cfg), \
             patch.object(anime_cards, "fetch_character_art", return_value=None), \
             patch.object(anime_cards.aiosqlite, "connect", return_value=fake_db):
            ok, feedback = await anime_cards.spawn_card(FakeBot(), 987654)

        self.assertTrue(ok, feedback)
        self.assertTrue(any("INSERT INTO anime_active_spawn" in query for query in fake_db.statements))
        self.assertTrue(any("UPDATE anime_guild_config SET next_spawn_at" in query for query in fake_db.statements))
        self.assertEqual(fake_db.commits, 1)

    async def test_one_click_claim_saves_collection_and_blocks_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "one-click-anime.sqlite3"
            with patch.object(anime_cards, "DB_PATH", db_path), patch.object(anime_cards, "DATA_DIR", Path(tmp)):
                await anime_cards.init_db()
                async with aiosqlite.connect(db_path) as db:
                    await db.execute("INSERT INTO anime_active_spawn(guild_id,character_name,anime_title,spawned_at,expires_at,message_id,channel_id) VALUES(?,?,?,?,?,?,?)",
                        (1, "Gojo Satoru", "Jujutsu Kaisen", 100, time.time() + 600, 44, 55))
                    await db.commit()
                first = await anime_cards.claim_anime_card(1, 200, "Gojo Satoru", "Jujutsu Kaisen", 44)
                second = await anime_cards.claim_anime_card(1, 200, "Gojo Satoru", "Jujutsu Kaisen", 44)
                self.assertEqual(first, "claimed")
                self.assertEqual(second, "duplicate")
                async with aiosqlite.connect(db_path) as db:
                    row = await (await db.execute("SELECT count FROM anime_collection WHERE guild_id=1 AND user_id=200")).fetchone()
                self.assertEqual(row[0], 1)

    async def test_claim_button_is_one_click_and_modal_is_removed(self):
        source = inspect.getsource(anime_cards.SpawnCardView.collect)
        self.assertIn("claim_anime_card(", source)
        self.assertNotIn("send_modal", source)
        self.assertNotIn("CollectAnimeModal", inspect.getsource(anime_cards))


if __name__ == "__main__":
    unittest.main()
