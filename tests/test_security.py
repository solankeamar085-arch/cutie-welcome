import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import security
import security_staff


class SecuritySettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "security.sqlite3"
        self.data_dir = Path(self.temp_dir.name) / "data"
        self.db_patch = patch.object(security, "DB_PATH", self.db_path)
        self.data_patch = patch.object(security, "DATA_DIR", self.data_dir)
        self.staff_db_patch = patch.object(security_staff, "DB_PATH", self.db_path)
        self.db_patch.start()
        self.data_patch.start()
        self.staff_db_patch.start()
        asyncio.run(security.init_db())

    def tearDown(self):
        self.db_patch.stop()
        self.data_patch.stop()
        self.staff_db_patch.stop()
        self.temp_dir.cleanup()

    def test_default_settings_are_safe_and_empty(self):
        settings = asyncio.run(security.get_security_settings(101))
        self.assertEqual(settings["guild_id"], 101)
        self.assertIsNone(settings["log_channel_id"])
        self.assertEqual(settings["auto_setup_completed"], 0)

    def test_log_channel_settings_persist_and_update(self):
        asyncio.run(security.save_log_setup(101, 202, 303, {
            "quarantine": 404, "prime": 405, "unbypassable": 406,
        }))
        settings = asyncio.run(security.get_security_settings(101))
        self.assertEqual(settings["log_channel_id"], 202)
        self.assertEqual(settings["log_category_id"], 303)
        self.assertEqual(settings["auto_setup_completed"], 1)
        self.assertEqual(settings["quarantine_role_id"], 404)
        self.assertEqual(settings["prime_security_role_id"], 405)
        self.assertEqual(settings["unbypassable_security_role_id"], 406)
        asyncio.run(security.save_log_setup(101, 204, 304))
        updated = asyncio.run(security.get_security_settings(101))
        self.assertEqual(updated["log_channel_id"], 204)
        self.assertEqual(updated["log_category_id"], 304)
        # A channel-only update must not erase previously persisted role IDs.
        self.assertEqual(updated["quarantine_role_id"], 404)
        self.assertEqual(updated["prime_security_role_id"], 405)
        self.assertEqual(updated["unbypassable_security_role_id"], 406)

    def test_shared_category_is_not_reused_for_security_acl(self):
        existing_log = MagicMock()
        existing_log.id = 10
        unrelated_channel = MagicMock()
        unrelated_channel.id = 11
        category = MagicMock()
        category.channels = [existing_log, unrelated_channel]
        self.assertTrue(security._category_has_other_channels(category, existing_log))

    def test_category_with_only_security_log_can_be_reused(self):
        existing_log = MagicMock()
        existing_log.id = 10
        category = MagicMock()
        category.channels = [existing_log]
        self.assertFalse(security._category_has_other_channels(category, existing_log))

    def test_empty_category_can_be_reused(self):
        category = MagicMock()
        category.channels = []
        self.assertFalse(security._category_has_other_channels(category, None))

    def test_missing_category_does_not_trigger_shared_category_guard(self):
        self.assertFalse(security._category_has_other_channels(None, None))


    def test_role_names_are_exact_and_safe_defaults_are_documented(self):
        self.assertEqual(security.QUARANTINE_ROLE_NAME, "[ Z+Cutie's Quarantine ]")
        self.assertEqual(security.PRIME_SECURITY_ROLE_NAME, "Cutie Prime Security™")
        self.assertEqual(security.UNBYPASSABLE_SECURITY_ROLE_NAME, "Cutie Unbypassable Security™")
        self.assertEqual(len(security.SECURITY_ROLE_NAMES), 3)

    def test_panel_includes_auto_setup_control(self):
        view = security.SecurityPanel(101)
        labels = [item.label for item in view.children]
        self.assertIn("Auto Setup", labels)
        self.assertIn("AntiNuke", labels)
        self.assertIn("Automod", labels)
        self.assertIn("Moderation", labels)
        self.assertIn("Whitelist", labels)
        self.assertIn("Staff Permissions", labels)

    def test_security_embed_explains_auto_setup(self):
        guild = MagicMock(spec=discord.Guild)
        embed = security.security_embed(guild)
        self.assertIn("Auto Setup", embed.description)
        self.assertIn("private security logs", embed.description.lower())


if __name__ == "__main__":
    unittest.main()
