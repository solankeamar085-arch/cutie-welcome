import asyncio
import tempfile
import unittest
from pathlib import Path

import leveling


class LevelingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        leveling.DB_PATH = Path(self.temp.name) / "levels.sqlite3"
        asyncio.run(leveling.init_db())

    def tearDown(self):
        self.temp.cleanup()

    def test_level_progress_boundaries(self):
        self.assertEqual(leveling.level_from_xp(0), (0, 0, 100))
        self.assertEqual(leveling.level_from_xp(99), (0, 99, 100))
        self.assertEqual(leveling.level_from_xp(100), (1, 0, leveling.xp_needed(1)))

    def test_rank_tiers(self):
        self.assertEqual(leveling.rank_for_level(0), "Unranked")
        self.assertEqual(leveling.rank_for_level(1), "Bronze")
        self.assertEqual(leveling.rank_for_level(10), "Gold")
        self.assertEqual(leveling.rank_for_level(50), "Grandmaster")

    def test_server_config_isolated_and_saved(self):
        asyncio.run(leveling.save_config(10, enabled=1, xp_min=10, xp_max=20, cooldown=30))
        asyncio.run(leveling.save_config(20, enabled=1, xp_min=5, xp_max=15, cooldown=60))
        self.assertEqual(asyncio.run(leveling.get_config(10))["xp_min"], 10)
        self.assertEqual(asyncio.run(leveling.get_config(20))["xp_min"], 5)

    def test_xp_cooldown_and_level_up(self):
        first = asyncio.run(leveling.add_message_xp(1, 2, 100, 60))
        second = asyncio.run(leveling.add_message_xp(1, 2, 25, 60))
        self.assertEqual(first, (0, 1, 100))
        self.assertIsNone(second)
        self.assertEqual(asyncio.run(leveling.get_member_xp(1, 2)), 100)

    def test_reward_role_can_be_saved_and_removed(self):
        asyncio.run(leveling.set_reward(1, 5, 1234))
        self.assertEqual(asyncio.run(leveling.reward_roles(1, 5)), [1234])
        asyncio.run(leveling.remove_reward(1, 5))
        self.assertEqual(asyncio.run(leveling.reward_roles(1, 5)), [])


if __name__ == "__main__":
    unittest.main()
