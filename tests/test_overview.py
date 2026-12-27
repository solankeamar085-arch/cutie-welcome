import sqlite3
import unittest

import overview


class OverviewEmbedStudioTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row

    def tearDown(self):
        self.con.close()

    def test_overview_category_health_percent(self):
        self.assertEqual(overview._percent([("A", True), ("B", False)]), (1, 2, 50))

    def test_overview_dropdown_includes_embed_studio(self):
        select = overview.CategorySelect()
        values = {option.value for option in select.options}
        self.assertIn("embeds", values)
        self.assertIn("utility", values)
        self.assertIn("welcome", values)
        self.assertIn("roles", values)
        self.assertIn("level", values)
        self.assertIn("support", values)
        self.assertNotIn("security", values)

    def test_overview_progress_bar_stays_ten_slots(self):
        self.assertEqual(len(overview._progress(50)), 10)
        self.assertEqual(len(overview._progress(0)), 10)
        self.assertEqual(len(overview._progress(100)), 10)

    def test_missing_embed_studio_table_is_off(self):
        self.assertFalse(overview._embed_studio_configured(self.con, 123))

    def test_no_saved_guild_configuration_is_off(self):
        self.con.execute(
            "CREATE TABLE cutie_custom_embeds (guild_id INTEGER PRIMARY KEY, channel_id INTEGER)"
        )
        self.assertFalse(overview._embed_studio_configured(self.con, 123))

    def test_saved_channel_marks_studio_configured_for_that_guild_only(self):
        self.con.execute(
            "CREATE TABLE cutie_custom_embeds (guild_id INTEGER PRIMARY KEY, channel_id INTEGER)"
        )
        self.con.execute("INSERT INTO cutie_custom_embeds VALUES(123, 456)")
        self.con.execute("INSERT INTO cutie_custom_embeds VALUES(789, NULL)")
        self.assertTrue(overview._embed_studio_configured(self.con, 123))
        self.assertFalse(overview._embed_studio_configured(self.con, 789))
        self.assertFalse(overview._embed_studio_configured(self.con, 999))


if __name__ == "__main__":
    unittest.main()
