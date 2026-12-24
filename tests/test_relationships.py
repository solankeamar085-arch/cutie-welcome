import asyncio
import tempfile
import unittest
from pathlib import Path

import relationships


class RelationshipPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = relationships.DB_PATH
        relationships.DB_PATH = Path(self.temp_dir.name) / "cutie-test.sqlite3"
        asyncio.run(relationships.init_relationship_db())

    def tearDown(self):
        relationships.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_pair_key_is_order_independent_and_rejects_self(self):
        self.assertEqual(relationships.pair_key(10, 20), (10, 20))
        self.assertEqual(relationships.pair_key(20, 10), (10, 20))
        with self.assertRaises(ValueError):
            relationships.pair_key(10, 10)

    def test_love_result_is_persisted_for_same_pair(self):
        async def scenario():
            await relationships.save_love(1, 22, 11, 76, 88, 79)
            first = await relationships.get_saved_love(1, 11, 22)
            reversed_pair = await relationships.get_saved_love(1, 22, 11)
            self.assertEqual(first["percent"], 76)
            self.assertEqual(reversed_pair["friendship"], 88)
            self.assertEqual(first["ship_score"], 79)
        asyncio.run(scenario())

    def test_marriage_is_unique_and_divorce_keeps_history(self):
        async def scenario():
            stamp = "2026-12-24T10:00:00+00:00"
            self.assertTrue(await relationships.record_marriage(5, 101, 202, stamp))
            self.assertFalse(await relationships.record_marriage(5, 101, 303, stamp))
            self.assertFalse(await relationships.record_marriage(5, 404, 202, stamp))
            active = await relationships.get_marriage(5, 202)
            self.assertEqual(active["user_one"], 101)
            removed = await relationships.remove_marriage(5, 101)
            self.assertIsNotNone(removed)
            self.assertIsNone(await relationships.get_marriage(5, 202))
            async with __import__("aiosqlite").connect(relationships.DB_PATH) as db:
                cur = await db.execute("SELECT action FROM marriage_history")
                rows = await cur.fetchall()
            self.assertEqual([row[0] for row in rows], ["married", "divorced"])
        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
