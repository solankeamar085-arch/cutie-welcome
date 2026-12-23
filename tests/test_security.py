import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import security


class SecuritySettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "security.sqlite3"
        self.data_dir = Path(self.temp_dir.name) / "data"
        self.db_patch = patch.object(security, "DB_PATH", self.db_path)
        self.data_patch = patch.object(security, "DATA_DIR", self.data_dir)
        self.db_patch.start()
        self.data_patch.start()
        asyncio.run(security.init_db())

    def tearDown(self):
        self.db_patch.stop()
        self.data_patch.stop()
        self.temp_dir.cleanup()

    def test_default_settings_are_safe_and_empty(self):
        settings = asyncio.run(security.get_security_settings(101))
        self.assertEqual(settings["guild_id"], 101)
        self.assertIsNone(settings["log_channel_id"])
        self.assertEqual(settings["auto_setup_completed"], 0)

    def test_log_channel_settings_persist_and_update(self):
        asyncio.run(security.save_log_setup(101, 202, 303))
        settings = asyncio.run(security.get_security_settings(101))
        self.assertEqual(settings["log_channel_id"], 202)
        self.assertEqual(settings["log_category_id"], 303)
        self.assertEqual(settings["auto_setup_completed"], 1)
        asyncio.run(security.save_log_setup(101, 204, 304))
        updated = asyncio.run(security.get_security_settings(101))
        self.assertEqual(updated["log_channel_id"], 204)
        self.assertEqual(updated["log_category_id"], 304)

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
