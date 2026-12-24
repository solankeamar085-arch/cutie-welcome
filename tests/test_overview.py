import sqlite3
import unittest

import overview


class OverviewEmbedStudioTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row

    def tearDown(self):
        self.con.close()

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
