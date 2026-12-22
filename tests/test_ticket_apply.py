import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path

import ticket_apply


class TicketApplyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        ticket_apply.DB_PATH = Path(self.temp_dir.name) / "cutie-test.sqlite3"
        asyncio.run(ticket_apply.init_db())

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_question_modal_has_exactly_five_inputs(self):
        modal = ticket_apply.QuestionModal(123)
        self.assertEqual(len(modal.children), 5)

    def test_ticket_channel_name_is_discord_safe_and_unique(self):
        self.assertEqual(
            ticket_apply.ticket_channel_name("🌸 User / Name!", 123456789),
            "ticket-user-name-123456789",
        )
        self.assertEqual(
            ticket_apply.ticket_channel_name("!!!", 42),
            "ticket-member-42",
        )

    def test_image_signature_validation(self):
        self.assertTrue(ticket_apply.valid_image_bytes(".png", b"\x89PNG\r\n\x1a\nrest"))
        self.assertTrue(ticket_apply.valid_image_bytes(".jpg", b"\xff\xd8\xffrest"))
        self.assertTrue(ticket_apply.valid_image_bytes(".gif", b"GIF89arest"))
        self.assertTrue(ticket_apply.valid_image_bytes(".webp", b"RIFFxxxxWEBPrest"))
        self.assertFalse(ticket_apply.valid_image_bytes(".png", b"GIF89a fake png"))
        self.assertFalse(ticket_apply.valid_image_bytes(".exe", b"MZ"))

    def test_database_enforces_one_open_ticket_per_member_and_guild(self):
        with ticket_apply.connect() as con:
            con.execute(
                "INSERT INTO cutie_tickets(guild_id,channel_id,opener_id,created_at) VALUES(1,10,20,'now')"
            )
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute(
                    "INSERT INTO cutie_tickets(guild_id,channel_id,opener_id,created_at) VALUES(1,11,20,'now')"
                )
            con.execute("UPDATE cutie_tickets SET status='closed' WHERE channel_id=10")
            con.execute(
                "INSERT INTO cutie_tickets(guild_id,channel_id,opener_id,created_at) VALUES(1,11,20,'now')"
            )
            con.execute(
                "INSERT INTO cutie_tickets(guild_id,channel_id,opener_id,created_at) VALUES(2,12,20,'now')"
            )

    def test_database_enforces_one_pending_application(self):
        with ticket_apply.connect() as con:
            con.execute(
                "INSERT INTO cutie_applications(guild_id,applicant_id,review_channel_id,review_message_id,created_at) VALUES(1,20,30,40,'now')"
            )
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute(
                    "INSERT INTO cutie_applications(guild_id,applicant_id,review_channel_id,review_message_id,created_at) VALUES(1,20,30,41,'now')"
                )
            con.execute("UPDATE cutie_applications SET status='rejected' WHERE review_message_id=40")
            con.execute(
                "INSERT INTO cutie_applications(guild_id,applicant_id,review_channel_id,review_message_id,created_at) VALUES(1,20,30,41,'now')"
            )
            con.execute(
                "INSERT INTO cutie_applications(guild_id,applicant_id,review_channel_id,review_message_id,created_at) VALUES(2,20,30,42,'now')"
            )


if __name__ == "__main__":
    unittest.main()
