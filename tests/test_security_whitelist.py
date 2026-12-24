import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import aiosqlite
import security_whitelist


class WhitelistTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "security.sqlite3"
        self.patch = patch.object(security_whitelist, "DB_PATH", self.path)
        self.patch.start()

        async def initialize():
            await security_whitelist.init_whitelist_db()
            async with aiosqlite.connect(self.path) as db:
                await db.execute("""
                    CREATE TABLE cutie_security_audit (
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

    def test_category_member_and_role_exemptions_are_guild_and_category_scoped(self):
        async def scenario():
            self.assertTrue(await security_whitelist.add_whitelist_entry(1, "everyone_here", "member", 100, 900))\n            self.assertTrue(await security_whitelist.is_whitelisted(1, "everyone_here", 100, set()))\n            self.assertFalse(await security_whitelist.is_whitelisted(1, "automod", 100, set()))\n            self.assertTrue(await security_whitelist.add_whitelist_entry(1, "automod", "member", 100, 900))
            self.assertTrue(await security_whitelist.add_whitelist_entry(1, "automod", "role", 200, 900))
            self.assertTrue(await security_whitelist.is_whitelisted(1, "automod", 100, set()))
            self.assertTrue(await security_whitelist.is_whitelisted(1, "automod", 101, {200}))
            self.assertFalse(await security_whitelist.is_whitelisted(2, "automod", 100, set()))
            self.assertFalse(await security_whitelist.is_whitelisted(1, "antinuke", 100, set()))
            self.assertFalse(await security_whitelist.is_whitelisted(1, "automod", 101, {201}))
        asyncio.run(scenario())

    def test_duplicate_add_is_idempotent_and_list_returns_entries(self):
        async def scenario():
            self.assertTrue(await security_whitelist.add_whitelist_entry(1, "antispam", "member", 7, 9))
            self.assertFalse(await security_whitelist.add_whitelist_entry(1, "antispam", "member", 7, 10))
            entries = await security_whitelist.list_whitelist_entries(1, "antispam")
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["target_type"], "member")
            self.assertEqual(entries[0]["target_id"], 7)
        asyncio.run(scenario())

    def test_remove_entry_reports_found_and_missing(self):
        async def scenario():
            await security_whitelist.add_whitelist_entry(1, "link_filter", "role", 22, 9)
            self.assertTrue(await security_whitelist.remove_whitelist_entry(1, "link_filter", "role", 22, 9))
            self.assertFalse(await security_whitelist.remove_whitelist_entry(1, "link_filter", "role", 22, 9))
            self.assertEqual(await security_whitelist.list_whitelist_entries(1, "link_filter"), [])
        asyncio.run(scenario())

    def test_invalid_category_target_and_ids_are_rejected(self):
        for args in (
            (1, "unknown", "member", 2, 3),
            (1, "automod", "everyone", 2, 3),
            (True, "automod", "member", 2, 3),
            (1, "automod", "member", -2, 3),
            (1, "automod", "role", 2, 0),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                asyncio.run(security_whitelist.add_whitelist_entry(*args))

    def test_invalid_lookup_fails_closed(self):
        async def scenario():
            self.assertFalse(await security_whitelist.is_whitelisted(1, "bad-category", 2, set()))
            self.assertFalse(await security_whitelist.is_whitelisted(1, "automod", 2, {True}))
            self.assertFalse(await security_whitelist.is_whitelisted(True, "automod", 2, set()))
        asyncio.run(scenario())

    def test_database_failure_is_distinguished_from_not_whitelisted(self):
        async def scenario():
            with patch.object(security_whitelist, "DB_PATH", Path("/missing-cutie-whitelist-dir/db.sqlite3")):
                with self.assertRaises(aiosqlite.Error):
                    await security_whitelist.is_whitelisted(1, "automod", 2, set())
        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
