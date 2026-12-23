import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import aiosqlite
import security_antinuke


class AntiNukeConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "security.sqlite3"
        self.patch = patch.object(security_antinuke, "DB_PATH", self.path)
        self.patch.start()
        async def initialize():
            await security_antinuke.init_antinuke_db()
            async with aiosqlite.connect(self.path) as db:
                await db.execute("""
                    CREATE TABLE IF NOT EXISTS cutie_security_audit (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        guild_id INTEGER NOT NULL, actor_id INTEGER NOT NULL,
                        action TEXT NOT NULL, target_type TEXT, target_id INTEGER,
                        details TEXT NOT NULL DEFAULT '{}',
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                await db.commit()
        asyncio.run(initialize())

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_rule_studio_view_has_controls_and_fits_discord_rows(self):
        view = security_antinuke.AntiNukeConfigView(1, 99)
        self.assertEqual(len(view.children), 6)
        self.assertEqual(sum(isinstance(item, __import__("discord").ui.Select) for item in view.children), 4)
        self.assertEqual(sum(isinstance(item, __import__("discord").ui.Button) for item in view.children), 2)
        self.assertLessEqual(max(item.row for item in view.children), 4)

    def test_default_rule_is_disabled_and_valid(self):
        config = asyncio.run(security_antinuke.get_rule_config(1, "channel_delete"))
        self.assertFalse(config["enabled"])
        self.assertEqual(config["threshold"], 3)
        self.assertIn("alert", config["punishments"])

    def test_save_and_load_rule_config(self):
        config = security_antinuke.validate_rule_config("channel_delete", {
            "enabled": True, "threshold": 5, "window_seconds": 20,
            "punishments": ["timeout", "alert", "timeout"],
            "timeout_seconds": 300, "exempt_role_ids": [4, 4],
            "exempt_member_ids": [8], "alert_channel_id": 9,
        })
        self.assertEqual(config["punishments"], ["timeout", "alert"])
        self.assertEqual(config["exempt_role_ids"], [4])
        saved = asyncio.run(security_antinuke.save_rule_config(1, "channel_delete", config, 99))
        loaded = asyncio.run(security_antinuke.get_rule_config(1, "channel_delete"))
        self.assertEqual(saved, loaded)
        self.assertEqual(loaded["threshold"], 5)

    def test_invalid_rule_and_values_rejected(self):
        with self.assertRaises(ValueError):
            security_antinuke.validate_rule_config("not_a_rule", {})
        with self.assertRaises(ValueError):
            security_antinuke.validate_rule_config("channel_delete", {"threshhold": 5})
        for config in (
            {"threshold": 1},
            {"threshold": True},
            {"window_seconds": 0},
            {"punishments": ["delete_everyone"]},
            {"punishments": [{"action": "ban"}]},
            {"punishments": [None]},
            {"timeout_seconds": 1},
            {"exempt_role_ids": [True]},
            {"alert_channel_id": -1},
        ):
            with self.subTest(config=config), self.assertRaises(ValueError):
                security_antinuke.validate_rule_config("channel_delete", config)

    def test_corrupt_persisted_config_fails_disabled(self):
        async def corrupt():
            await security_antinuke.save_rule_config(1, "channel_delete", {"enabled": True}, 99)
            async with aiosqlite.connect(self.path) as db:
                await db.execute("UPDATE cutie_antinuke_rules SET config_json='bad-json' WHERE guild_id=1")
                await db.commit()
        asyncio.run(corrupt())
        loaded = asyncio.run(security_antinuke.get_rule_config(1, "channel_delete"))
        self.assertFalse(loaded["enabled"])

    def test_threshold_counter_scoped_by_guild_rule_actor_and_window(self):
        async def scenario():
            config = {"enabled": True, "threshold": 2, "window_seconds": 10}
            await security_antinuke.save_rule_config(1, "channel_delete", config, 99)
            first = await security_antinuke.record_event_and_check_threshold(1, "channel_delete", 7, 100)
            second = await security_antinuke.record_event_and_check_threshold(1, "channel_delete", 7, 105)
            other_actor = await security_antinuke.record_event_and_check_threshold(1, "channel_delete", 8, 106)
            other_guild = await security_antinuke.record_event_and_check_threshold(2, "channel_delete", 7, 106)
            expired = await security_antinuke.record_event_and_check_threshold(1, "channel_delete", 7, 120)
            self.assertFalse(first[0])
            self.assertTrue(second[0])
            self.assertFalse(other_actor[0])
            self.assertFalse(other_guild[0])
            self.assertFalse(expired[0])
        asyncio.run(scenario())


    def test_threshold_triggers_once_on_crossing_not_every_event_in_burst(self):
        async def scenario():
            config = {"enabled": True, "threshold": 2, "window_seconds": 10}
            await security_antinuke.save_rule_config(1, "channel_delete", config, 99)
            first = await security_antinuke.record_event_and_check_threshold(1, "channel_delete", 7, 100)
            crossing = await security_antinuke.record_event_and_check_threshold(1, "channel_delete", 7, 101)
            later = await security_antinuke.record_event_and_check_threshold(1, "channel_delete", 7, 102)
            self.assertFalse(first[0])
            self.assertTrue(crossing[0])
            self.assertFalse(later[0])
            self.assertEqual(later[1], 3)
        asyncio.run(scenario())

    def test_event_at_exact_window_cutoff_is_counted(self):
        async def scenario():
            config = {"enabled": True, "threshold": 2, "window_seconds": 10}
            await security_antinuke.save_rule_config(1, "channel_delete", config, 99)
            first = await security_antinuke.record_event_and_check_threshold(
                1, "channel_delete", 7, 100
            )
            # At t=110 the event from t=100 is exactly on the inclusive cutoff.
            second = await security_antinuke.record_event_and_check_threshold(
                1, "channel_delete", 7, 110
            )
            self.assertFalse(first[0])
            self.assertTrue(second[0])
            self.assertEqual(second[1], 2)
        asyncio.run(scenario())

    def test_events_from_different_rules_do_not_share_threshold(self):
        async def scenario():
            config = {"enabled": True, "threshold": 2, "window_seconds": 10}
            await security_antinuke.save_rule_config(1, "channel_delete", config, 99)
            await security_antinuke.save_rule_config(1, "role_delete", config, 99)
            channel_event = await security_antinuke.record_event_and_check_threshold(
                1, "channel_delete", 7, 100
            )
            role_event = await security_antinuke.record_event_and_check_threshold(
                1, "role_delete", 7, 101
            )
            channel_second = await security_antinuke.record_event_and_check_threshold(
                1, "channel_delete", 7, 102
            )
            self.assertFalse(channel_event[0])
            self.assertFalse(role_event[0])
            self.assertTrue(channel_second[0])
            self.assertEqual(channel_second[1], 2)
        asyncio.run(scenario())

    def test_event_just_outside_window_is_expired(self):
        async def scenario():
            config = {"enabled": True, "threshold": 2, "window_seconds": 10}
            await security_antinuke.save_rule_config(1, "channel_delete", config, 99)
            first = await security_antinuke.record_event_and_check_threshold(
                1, "channel_delete", 7, 100
            )
            second = await security_antinuke.record_event_and_check_threshold(
                1, "channel_delete", 7, 110.001
            )
            self.assertFalse(first[0])
            self.assertFalse(second[0])
            self.assertEqual(second[1], 1)
        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
