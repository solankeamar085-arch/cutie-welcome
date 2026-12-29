import unittest
from types import SimpleNamespace

import discord
from welcome import format_message


class WelcomeMentionTests(unittest.TestCase):
    def test_user_tags_render_display_name_and_username_safely(self):
        guild = SimpleNamespace(name="Test Server", member_count=2, id=987654321, created_at=None)
        member = SimpleNamespace(
            id=123456789,
            mention="<@123456789>",
            display_name="Mira",
            name="mira_user",
            guild=guild,
            joined_at=None,
            created_at=None,
        )
        rendered = format_message("Hi {user} / {mention} / {username}", member)
        self.assertEqual(rendered, "Hi Mira / Mira / mira\\_user")
        self.assertNotIn("<@123456789>", rendered)


if __name__ == "__main__":
    unittest.main()
