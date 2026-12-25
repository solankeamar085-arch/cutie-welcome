import unittest

import discord

import success_messages


class SuccessMessageTests(unittest.TestCase):
    def test_success_embed_contains_feature_result_and_cutie_footer(self):
        embed = success_messages.success_embed(
            "Role Created!",
            "The Moderator role is ready.",
            color=0xBFE8D0,
            theme="🎁  ✧  🛡️  ✧  💗",
        )
        self.assertEqual(embed.title, "✨ Role Created!")
        self.assertIn("The Moderator role is ready.", embed.description)
        self.assertIn("Completed successfully", embed.description)
        self.assertIn("\n\nThe Moderator role is ready.\n\n", embed.description)
        self.assertNotIn("\\n", embed.description)
        self.assertEqual(embed.color.value, 0xBFE8D0)
        self.assertEqual(embed.footer.text, "CUTIE • Sweet little success 🌷")

    def test_loading_embed_is_distinct_from_final_success(self):
        loading = success_messages.loading_embed("Almost ready…")
        success = success_messages.success_embed("Saved!", "Settings updated.")
        self.assertIn("⏳", loading.title)
        self.assertIn("Please wait", loading.footer.text)
        self.assertIn("\n\nA little moment…", loading.description)
        self.assertNotIn("\\n", loading.description)
        self.assertNotEqual(loading.title, success.title)
        self.assertIn("Completed successfully", success.description)

    def test_feature_theme_and_description_are_preserved(self):
        theme = "🌿  ✧  🎒  ✧  💗"
        embed = success_messages.success_embed("Pokémon Caught!", "Pikachu joined the collection.", theme=theme)
        self.assertTrue(embed.description.startswith(theme))
        self.assertIn("Pikachu joined the collection.", embed.description)


if __name__ == "__main__":
    unittest.main()
