import unittest

import discord
from discord.ext import commands

from cute_interactions import GIF_ACTIONS, build_caption, register_commands, valid_gif_url


class CuteInteractionsTests(unittest.TestCase):
    def test_all_short_commands_are_registered_in_action_map(self):
        expected = {
            "hug", "kiss", "miss", "pat", "cuddle", "wave",
            "slap", "smile", "blush", "comfort", "compliment", "gift",
        }
        self.assertEqual(set(GIF_ACTIONS), expected)

    def test_commands_register_as_prefix_commands_not_slash_commands(self):
        bot = commands.Bot(command_prefix=["!", "c."], intents=discord.Intents.none())
        register_commands(bot)
        self.assertEqual({command.name for command in bot.commands if command.name != "help"}, set(GIF_ACTIONS))
        self.assertEqual(set(bot.tree.get_commands()), set())
        self.assertIsNotNone(bot.get_command("kiss"))
        self.assertIsNotNone(bot.get_command("hug"))
        self.assertIsNotNone(bot.get_command("ckiss"))
        self.assertIsNotNone(bot.get_command("chug"))

    def test_only_https_gifukai_gif_urls_are_accepted(self):
        self.assertTrue(valid_gif_url("https://cdn.gifukai.com/hug/test.gif"))
        self.assertFalse(valid_gif_url("http://cdn.gifukai.com/hug/test.gif"))
        self.assertFalse(valid_gif_url("https://example.com/image.gif"))
        self.assertFalse(valid_gif_url("https://cdn.gifukai.com/page.html"))

    def test_caption_mentions_actor_and_target_with_cute_message(self):
        caption = build_caption("kiss", "CHHAVA", "Priya")
        self.assertIn("CHHAVA", caption)
        self.assertIn("Priya", caption)
        self.assertIn("♡", caption)


if __name__ == "__main__":
    unittest.main()
