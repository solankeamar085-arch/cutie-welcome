"""Tests for LOVE Poll System configuration, validation and persistent UI."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

import discord
from discord.ext import commands

import poll_system


class PollSystemTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = poll_system.DB_PATH
        poll_system.DB_PATH = Path(self.temp_dir.name) / "poll-test.sqlite3"
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        asyncio.run(poll_system.setup(bot))
        asyncio.run(bot.close())

    def tearDown(self):
        poll_system.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_config_defaults_and_persistence(self):
        cfg = poll_system.get_config(123)
        self.assertIsNone(cfg["channel_id"])
        self.assertEqual(json.loads(cfg["emojis"]), ["📊", "🌸", "💗", "✨", "🎀"])
        poll_system.update_config(123, channel_id=456, multi_vote=1, anonymous=1)
        saved = poll_system.get_config(123)
        self.assertEqual(saved["channel_id"], 456)
        self.assertEqual(saved["multi_vote"], 1)
        self.assertEqual(saved["anonymous"], 1)
        self.assertNotEqual(poll_system.get_config(124)["channel_id"], 456)

    def test_options_are_split_unique_and_limited(self):
        self.assertEqual(poll_system.parse_options("Yes | No | Maybe"), ["Yes", "No", "Maybe"])
        with self.assertRaises(ValueError):
            poll_system.parse_options("Yes | Yes")
        with self.assertRaises(ValueError):
            poll_system.parse_options("Only one")

    def test_emojis_accept_unicode_and_custom_server_emoji_tokens(self):
        parsed = poll_system.parse_emojis("🌸, <:cutie:123456789012345678>", 2, ["📊"])
        self.assertEqual(parsed, ["🌸", "<:cutie:123456789012345678>"])
        self.assertEqual(poll_system.parse_emojis("", 2, ["🌸"]), ["🌸", "🌸"])
        self.assertEqual(poll_system.parse_emojis("", 6, ["📊", "🌸"]), ["📊", "🌸", "📊", "🌸", "📊", "🌸"])
        with self.assertRaises(ValueError):
            poll_system.parse_emojis("bad emoji", 2, ["📊"])

    def test_expiry_closes_only_polls_past_deadline(self):
        now = 2_000_000_000.0
        with poll_system.connect() as con:
            con.execute(
                "INSERT INTO cutie_polls(guild_id,channel_id,question,options,emojis,closes_at,closed,created_by,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (123, 456, "Expired", json.dumps(["Yes", "No"]), json.dumps(["🌸", "💗"]), now - 1, 0, 1, now - 100),
            )
            expired_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
            con.execute(
                "INSERT INTO cutie_polls(guild_id,channel_id,question,options,emojis,closes_at,closed,created_by,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (123, 456, "Still open", json.dumps(["Yes", "No"]), json.dumps(["🌸", "💗"]), now + 60, 0, 1, now - 100),
            )
            open_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
            con.commit()
        expired = poll_system.close_expired_polls(now)
        self.assertEqual([row["poll_id"] for row in expired], [expired_id])
        self.assertEqual(poll_system.get_poll(expired_id)["closed"], 1)
        self.assertEqual(poll_system.get_poll(open_id)["closed"], 0)

    def test_public_poll_lists_voters_but_anonymous_poll_hides_them(self):
        with poll_system.connect() as con:
            cur = con.execute(
                "INSERT INTO cutie_polls(guild_id,channel_id,question,options,emojis,anonymous,closed,created_by,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (123, 456, "Public", json.dumps(["Yes", "No"]), json.dumps(["🌸", "💗"]), 0, 0, 1, 1.0),
            )
            public_id = cur.lastrowid
            con.execute(
                "INSERT INTO cutie_poll_votes(poll_id,user_id,option_indexes,updated_at) VALUES(?,?,?,?)",
                (public_id, 999, json.dumps([0]), 2.0),
            )
            cur = con.execute(
                "INSERT INTO cutie_polls(guild_id,channel_id,question,options,emojis,anonymous,closed,created_by,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (123, 456, "Anonymous", json.dumps(["Yes", "No"]), json.dumps(["🌸", "💗"]), 1, 0, 1, 1.0),
            )
            anonymous_id = cur.lastrowid
            con.execute(
                "INSERT INTO cutie_poll_votes(poll_id,user_id,option_indexes,updated_at) VALUES(?,?,?,?)",
                (anonymous_id, 888, json.dumps([1]), 2.0),
            )
            con.commit()
        public = poll_system.get_poll(public_id)
        anonymous = poll_system.get_poll(anonymous_id)
        self.assertIn("<@999>", poll_system.poll_voter_summary(public))
        self.assertIsNone(poll_system.poll_voter_summary(anonymous))
        self.assertIn("Public voters", [field.name for field in poll_system.poll_embed(public).fields])
        self.assertNotIn("Public voters", [field.name for field in poll_system.poll_embed(anonymous).fields])
        self.assertNotIn("<@888>", str(poll_system.poll_embed(anonymous).to_dict()))

    def test_panel_and_vote_view_construct(self):
        embed = poll_system.panel_embed(123)
        self.assertIn("Poll Channel", embed.description)
        self.assertIn("Not set", embed.description)
        view = poll_system.PollVoteView(777, ["Yes", "No"], ["🌸", "💗"], False)
        self.assertEqual(len(view.children), 2)
        self.assertTrue(any(isinstance(child, discord.ui.Select) for child in view.children))
        self.assertTrue(all(child.custom_id for child in view.children))

    def test_vote_and_close_confirmations_use_staged_animation(self):
        source = Path(poll_system.__file__).read_text(encoding="utf-8")
        self.assertIn("Vote Saved!", source)
        self.assertIn("Poll Closed!", source)
        self.assertIn("await animate_interaction_success", source)

    def test_setup_registers_poll_system_slash_command(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        asyncio.run(poll_system.setup(bot))
        group = bot.tree.get_command("poll")
        self.assertIsNotNone(group)
        self.assertEqual([command.name for command in group.commands], ["system"])
        asyncio.run(bot.close())


if __name__ == "__main__":
    unittest.main()
