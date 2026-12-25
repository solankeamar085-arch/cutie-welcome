"""Tests for CUTIE Threat / Question setup persistence and command registration."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord.ext import commands

import threat_questions


class ThreatQuestionsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = threat_questions.DB_PATH
        threat_questions.DB_PATH = Path(self.temp_dir.name) / "cutie-test.sqlite3"
        with threat_questions.connect() as con:
            con.execute("""
                CREATE TABLE cutie_threat_config (
                    guild_id INTEGER PRIMARY KEY,
                    question_channel_id INTEGER,
                    question_post_channel_id INTEGER,
                    thread_post_channel_id INTEGER,
                    submit_role_id INTEGER,
                    staff_role_id INTEGER,
                    reaction_emojis TEXT NOT NULL DEFAULT '💗, 🌸, ✨',
                    enabled INTEGER NOT NULL DEFAULT 1
                )
            """)
            con.commit()

    def tearDown(self):
        threat_questions.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_config_defaults_and_per_guild_persistence(self):
        cfg = threat_questions.get_config(123)
        self.assertEqual(cfg["guild_id"], 123)
        self.assertEqual(cfg["reaction_emojis"], "💗, 🌸, ✨")
        self.assertEqual(cfg["enabled"], 1)
        threat_questions.update_config(
            123, question_channel_id=10, question_post_channel_id=11,
            thread_post_channel_id=12, submit_role_id=20, staff_role_id=21,
            reaction_emojis="💗, 🌸", enabled=0,
        )
        saved = threat_questions.get_config(123)
        self.assertEqual(saved["question_channel_id"], 10)
        self.assertEqual(saved["question_post_channel_id"], 11)
        self.assertEqual(saved["thread_post_channel_id"], 12)
        self.assertEqual(saved["submit_role_id"], 20)
        self.assertEqual(saved["staff_role_id"], 21)
        self.assertEqual(saved["reaction_emojis"], "💗, 🌸")
        self.assertEqual(saved["enabled"], 0)
        self.assertNotEqual(threat_questions.get_config(124)["question_channel_id"], 10)

    def test_panel_displays_unconfigured_channels_and_default_emojis(self):
        embed = threat_questions.panel_embed(555)
        self.assertIn("Question Channel", embed.description)
        self.assertIn("Not set", embed.description)
        self.assertIn("💗, 🌸, ✨", embed.description)

    def test_setup_views_keep_selects_and_buttons_separate(self):
        # Constructing each View makes discord.py validate its 5-row layout.
        config_view = threat_questions.ConfigView(555)
        action_view = threat_questions.ActionView(555)
        self.assertEqual(len(config_view.children), 5)
        self.assertEqual(len(action_view.children), 3)
        self.assertTrue(all(isinstance(item, (discord.ui.ChannelSelect, discord.ui.RoleSelect)) for item in config_view.children))
        self.assertTrue(all(isinstance(item, discord.ui.Button) for item in action_view.children))


    def test_question_mark_message_forwarded_plainly_with_reaction_not_thread(self):
        message = MagicMock(spec=discord.Message)
        message.guild.id = 123
        message.author.bot = False
        message.author.mention = "<@456>"
        message.webhook_id = None
        message.channel = MagicMock(spec=discord.TextChannel)
        message.channel.id = 10
        message.type = discord.MessageType.default
        message.content = "Why is CUTIE so cute?"
        message.attachments = []
        message.add_reaction = AsyncMock()
        post_channel = MagicMock(spec=discord.TextChannel)
        post_channel.id = 11
        post_channel.send = AsyncMock()
        message.guild.get_channel = MagicMock(return_value=post_channel)
        cfg = {"enabled": 1, "question_channel_id": 10, "question_post_channel_id": 11, "thread_post_channel_id": 12}
        with patch.object(threat_questions, "get_config", return_value=cfg):
            asyncio.run(threat_questions.handle_message(message))
        message.add_reaction.assert_awaited_once_with("❓")
        post_channel.send.assert_awaited_once()
        sent = post_channel.send.await_args.args[0]
        self.assertIn("❓ **Question**", sent)
        self.assertIn("Why is CUTIE so cute?", sent)
        message.create_thread.assert_not_awaited()

    def test_question_channel_message_without_question_mark_is_ignored(self):
        message = MagicMock(spec=discord.Message)
        message.guild.id = 123
        message.author.bot = False
        message.webhook_id = None
        message.channel = MagicMock(spec=discord.TextChannel)
        message.channel.id = 10
        message.type = discord.MessageType.default
        message.content = "Hello everyone"
        message.attachments = []
        message.add_reaction = AsyncMock()
        message.delete = AsyncMock()
        message.channel.send = AsyncMock()
        message.create_thread = AsyncMock()
        cfg = {"enabled": 1, "question_channel_id": 10, "question_post_channel_id": 11, "thread_post_channel_id": 12}
        with patch.object(threat_questions, "get_config", return_value=cfg), patch.object(threat_questions.asyncio, "sleep", new=AsyncMock()):
            asyncio.run(threat_questions.handle_message(message))
        message.delete.assert_awaited_once()
        message.channel.send.assert_awaited_once()
        reminder = message.channel.send.await_args.args[0]
        self.assertIn("Question Reminder", reminder)
        self.assertIn("(?)", reminder)
        message.add_reaction.assert_not_awaited()
        message.create_thread.assert_not_awaited()

    def test_thread_post_channel_still_creates_discussion_thread(self):
        message = MagicMock(spec=discord.Message)
        message.guild.id = 123
        message.author.bot = False
        message.webhook_id = None
        message.channel = MagicMock(spec=discord.TextChannel)
        message.channel.id = 12
        message.type = discord.MessageType.default
        message.content = "Discuss this threat topic"
        message.attachments = []
        message.create_thread = AsyncMock()
        cfg = {"enabled": 1, "question_channel_id": 10, "question_post_channel_id": 11, "thread_post_channel_id": 12}
        with patch.object(threat_questions, "get_config", return_value=cfg):
            asyncio.run(threat_questions.handle_message(message))
        message.create_thread.assert_awaited_once_with(
            name="Question • Discuss this threat topic", auto_archive_duration=1440
        )

    def test_auto_thread_ignores_messages_outside_thread_post_channel(self):
        message = MagicMock(spec=discord.Message)
        message.guild.id = 123
        message.author.bot = False
        message.webhook_id = None
        message.channel = MagicMock(spec=discord.TextChannel)
        message.channel.id = 99
        message.type = discord.MessageType.default
        message.content = "This should not become a thread"
        message.attachments = []
        message.create_thread = AsyncMock()
        with patch.object(threat_questions, "get_config", return_value={"enabled": 1, "question_channel_id": 10, "question_post_channel_id": 11, "thread_post_channel_id": 12}):
            asyncio.run(threat_questions.handle_message(message))
        message.create_thread.assert_not_awaited()

    def test_setup_registers_threat_command_group(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        asyncio.run(threat_questions.setup(bot))
        threat_group = bot.tree.get_command("threat")
        self.assertIsNotNone(threat_group)
        self.assertEqual({command.name for command in threat_group.commands}, {"setup", "ask"})
        asyncio.run(bot.close())


if __name__ == "__main__":
    unittest.main()
