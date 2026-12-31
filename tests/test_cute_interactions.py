import unittest
from cute_interactions import GIF_ACTIONS, valid_gif_url, build_caption, make_interaction_command


class CuteInteractionsTests(unittest.TestCase):
    def test_all_short_commands_are_registered_in_action_map(self):
        expected = {"chug", "ckiss", "cmiss", "cpat", "ccuddle", "cwave",
                    "cslap", "csmile", "cblush", "ccomfort", "ccompliment", "cgift"}
        self.assertEqual(set(GIF_ACTIONS), expected)

    def test_prefix_commands_resolve_to_love_action_names(self):
        expected = {"hug", "kiss", "miss", "pat", "cuddle", "wave", "slap",
                    "smile", "blush", "comfort", "compliment", "gift"}
        actual = {make_interaction_command(key, values[0], values[1]).name
                  for key, values in GIF_ACTIONS.items()}
        self.assertEqual(actual, expected)

    def test_only_https_gifukai_gif_urls_are_accepted(self):
        self.assertTrue(valid_gif_url("https://cdn.gifukai.com/hug/test.gif"))
        self.assertFalse(valid_gif_url("http://cdn.gifukai.com/hug/test.gif"))
        self.assertFalse(valid_gif_url("https://example.com/image.gif"))
        self.assertFalse(valid_gif_url("https://cdn.gifukai.com/page.html"))

    def test_caption_mentions_actor_and_target_with_cute_message(self):
        caption = build_caption("chug", "<@123>", "<@456>")
        self.assertIn("<@123>", caption)
        self.assertIn("<@456>", caption)
        self.assertIn("♡", caption)


if __name__ == "__main__":
    unittest.main()
