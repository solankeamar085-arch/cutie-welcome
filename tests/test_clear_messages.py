import unittest
from datetime import timedelta

import discord

import clear_messages


class ClearMessagesTests(unittest.TestCase):
    def test_no_member_means_every_message_matches(self):
        message = type("Message", (), {"author": type("Author", (), {"id": 42})()})()
        self.assertTrue(clear_messages.matches_author(message, None))

    def test_member_filter_only_matches_selected_author(self):
        selected = type("Member", (), {"id": 42})()
        matching = type("Message", (), {"author": type("Author", (), {"id": 42})()})()
        other = type("Message", (), {"author": type("Author", (), {"id": 99})()})()
        self.assertTrue(clear_messages.matches_author(matching, selected))
        self.assertFalse(clear_messages.matches_author(other, selected))

    def test_bulk_delete_age_boundary_is_strictly_under_14_days(self):
        now = discord.utils.utcnow()
        recent = type("Message", (), {"created_at": now - timedelta(days=13, hours=23)})()
        exactly_14_days = type("Message", (), {"created_at": now - timedelta(days=14)})()
        old = type("Message", (), {"created_at": now - timedelta(days=20)})()
        self.assertTrue(clear_messages.is_bulk_deletable(recent, now))
        self.assertFalse(clear_messages.is_bulk_deletable(exactly_14_days, now))
        self.assertFalse(clear_messages.is_bulk_deletable(old, now))

    def test_bulk_batch_limit_matches_discord_api(self):
        self.assertEqual(clear_messages.BULK_LIMIT, 100)
        self.assertEqual(clear_messages.clear_command.name, "clear")


if __name__ == "__main__":
    unittest.main()
