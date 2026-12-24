import unittest

import discord
from discord.ext import commands

import anime_cards


class AnimeCollectionTests(unittest.TestCase):
    def test_collection_description_uses_real_newlines_and_counts(self):
        rows = [
            ("Gojo Satoru", "Jujutsu Kaisen", 2),
            ("Anya Forger", "Spy x Family", 1),
        ]
        description = anime_cards.format_member_collection(rows)
        self.assertIn("**Unique cards:** 2\n", description)
        self.assertIn("**Total cards owned:** 3\n\n", description)
        self.assertIn("🎴 **Gojo Satoru**", description)
        self.assertNotIn("\\n", description)

    def test_empty_collection_has_friendly_message(self):
        description = anime_cards.format_member_collection([])
        self.assertIn("**Unique cards:** 0", description)
        self.assertIn("**Total cards owned:** 0", description)
        self.assertIn("has not collected any anime cards yet", description)

    def test_prefix_collection_command_uses_expected_c_dot_name(self):
        bot = commands.Bot(command_prefix="C.", intents=discord.Intents.none())
        anime_cards.register_commands(bot)
        command = bot.get_command("collection")
        self.assertIsNotNone(command)
        self.assertIn("animecollection", command.aliases)
        self.assertIsNone(bot.get_command("c.collection"))


if __name__ == "__main__":
    unittest.main()
