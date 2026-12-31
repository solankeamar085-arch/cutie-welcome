import asyncio
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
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

    def test_sequential_channel_names_match_requested_format(self):
        self.assertEqual(ticket_apply.numbered_channel_name("Ticket", 1), "Ticket-01")
        self.assertEqual(ticket_apply.numbered_channel_name("Ticket", 12), "Ticket-12")
        self.assertEqual(ticket_apply.numbered_channel_name("Help-desk", 3), "Help-desk-03")
        self.assertEqual(ticket_apply.numbered_channel_name("Apply", 7), "Apply-07")
        self.assertEqual(ticket_apply.numbered_channel_name("Apply", 120), "Apply-120")

    def test_environment_banner_accepts_http_and_https_urls(self):
        with patch.dict("os.environ", {"TICKET_PANEL_BANNER": " https://cdn.example/banner.png "}):
            self.assertEqual(ticket_apply.environment_banner_url("TICKET_PANEL_BANNER"), "https://cdn.example/banner.png")
        with patch.dict("os.environ", {"APPLY_PANEL_BANNER": "http://images.example/apply.webp"}):
            self.assertEqual(ticket_apply.environment_banner_url("APPLY_PANEL_BANNER"), "http://images.example/apply.webp")

    def test_environment_banner_rejects_non_http_and_malformed_urls(self):
        for value in ("", "javascript:alert(1)", "https:///missing-host", "https://user:pass@example.com/banner.png"):
            with patch.dict("os.environ", {"TICKET_PANEL_BANNER": value}):
                self.assertIsNone(ticket_apply.environment_banner_url("TICKET_PANEL_BANNER"))

    def test_environment_banner_embed_has_image_only_and_correct_color(self):
        banner = ticket_apply.panel_banner_embed("https://cdn.example/banner.png", ticket_apply.PURPLE)
        self.assertEqual(banner.image.url, "https://cdn.example/banner.png")
        self.assertEqual(banner.color.value, ticket_apply.PURPLE)
        self.assertIsNone(banner.description)

    def test_panel_banner_appears_below_text_and_keeps_description(self):
        image_path = Path(self.temp_dir.name) / "banner.png"
        image_path.write_bytes(b"\x89PNG\r\n\x1a\nminimal")
        panel, upload = ticket_apply.panel_embed_and_file("Support title", "Panel description", image_path)
        try:
            self.assertEqual(panel.title, "Support title")
            self.assertEqual(panel.description, "Panel description")
            self.assertEqual(panel.image.url, "attachment://banner.png")
            self.assertEqual(upload.filename, "banner.png")
        finally:
            # discord.File owns an open file handle; close it in the test so
            # the suite does not leak handles or emit ResourceWarning.
            upload.close()

    def test_report_embed_uses_real_line_breaks_and_contains_staff_details(self):
        report = ticket_apply.report_embed(
            7, "<@111>", 111, "<@222>", 222, "  Please review this report.  "
        )
        self.assertIn("\nReporter:", report.description)
        self.assertIn("\nReported member:", report.description)
        self.assertIn("\n\n**Reason / details**\nPlease review this report.", report.description)
        self.assertNotIn(r"\n", report.description)

    def test_image_signature_validation(self):
        self.assertTrue(ticket_apply.valid_image_bytes(".png", b"\x89PNG\r\n\x1a\nrest"))
        self.assertTrue(ticket_apply.valid_image_bytes(".jpg", b"\xff\xd8\xffrest"))
        self.assertTrue(ticket_apply.valid_image_bytes(".gif", b"GIF89arest"))
        self.assertTrue(ticket_apply.valid_image_bytes(".webp", b"RIFFxxxxWEBPrest"))
        self.assertFalse(ticket_apply.valid_image_bytes(".png", b"GIF89a fake png"))
        self.assertFalse(ticket_apply.valid_image_bytes(".exe", b"MZ"))

    def test_database_migrates_sequential_numbers_per_guild(self):
        with ticket_apply.connect() as con:
            con.execute("INSERT INTO cutie_tickets(guild_id,channel_id,opener_id,created_at) VALUES(10,100,1,'old')")
            con.execute("INSERT INTO cutie_tickets(guild_id,channel_id,opener_id,created_at) VALUES(10,101,2,'old')")
            con.execute("INSERT INTO cutie_tickets(guild_id,channel_id,opener_id,created_at) VALUES(20,200,1,'old')")
            con.execute("INSERT INTO cutie_applications(guild_id,applicant_id,review_channel_id,review_message_id,created_at) VALUES(10,1,30,40,'old')")
            con.execute("INSERT INTO cutie_applications(guild_id,applicant_id,review_channel_id,review_message_id,created_at) VALUES(10,2,30,41,'old')")
            con.execute("INSERT INTO cutie_applications(guild_id,applicant_id,review_channel_id,review_message_id,created_at) VALUES(20,1,30,42,'old')")
        asyncio.run(ticket_apply.init_db())
        with ticket_apply.connect() as con:
            tickets = con.execute("SELECT guild_id,ticket_number FROM cutie_tickets ORDER BY guild_id,channel_id").fetchall()
            applications = con.execute("SELECT guild_id,application_number FROM cutie_applications ORDER BY guild_id,review_message_id").fetchall()
        self.assertEqual([(r["guild_id"],r["ticket_number"]) for r in tickets], [(10,1),(10,2),(20,1)])
        self.assertEqual([(r["guild_id"],r["application_number"]) for r in applications], [(10,1),(10,2),(20,1)])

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

    def test_configuration_is_isolated_per_guild_and_saved(self):
        ticket_apply.save(101, ticket_title="Guild A ticket", ticket_staff_role=555)
        ticket_apply.save(202, ticket_title="Guild B ticket", ticket_staff_role=777)
        self.assertEqual(ticket_apply.config(101)["ticket_title"], "Guild A ticket")
        self.assertEqual(ticket_apply.config(101)["ticket_staff_role"], 555)
        self.assertEqual(ticket_apply.config(202)["ticket_title"], "Guild B ticket")
        self.assertEqual(ticket_apply.config(202)["ticket_staff_role"], 777)

    def test_ticket_footer_config_is_saved_and_migrated(self):
        ticket_apply.save(303, ticket_footer="Support team • Open daily")
        self.assertEqual(ticket_apply.config(303)["ticket_footer"], "Support team • Open daily")
        with ticket_apply.connect() as con:
            columns = {row["name"] for row in con.execute("PRAGMA table_info(cutie_ta_config)")}
        self.assertIn("ticket_footer", columns)

    def test_ticket_studio_contains_setup_controls(self):
        studio = ticket_apply.TicketStudio(303)
        labels = {item.label for item in studio.children if hasattr(item, "label")}
        self.assertIn("Ticket Staff Role", labels)
        self.assertIn("Report Staff Roles", labels)
        self.assertIn("Edit Panel Text", labels)
        self.assertIn("Ticket Logs", labels)
        self.assertIn("Publish Ticket Panel", labels)
        placeholders = {item.placeholder for item in studio.children if hasattr(item, "placeholder")}
        self.assertIn("📍 Ticket public panel channel", placeholders)
        self.assertIn("📜 Transcript log channel", placeholders)

    def test_control_center_exposes_all_studios_and_refresh(self):
        panel = ticket_apply.HomePanel(303)
        labels = {item.label for item in panel.children if hasattr(item, "label")}
        self.assertTrue({"Ticket Studio", "Apply Studio", "Permission Studio", "Banner Studio", "Refresh", "Home"}.issubset(labels))

    def test_apply_studio_exposes_staff_text_and_question_controls(self):
        studio = ticket_apply.ApplyStudio(303)
        labels = {item.label for item in studio.children if hasattr(item, "label")}
        self.assertTrue({"Application Staff Role", "Edit Apply Panel Text", "Edit Questions", "Publish Apply Panel"}.issubset(labels))

    def test_permission_studio_exposes_manager_role_clear_controls(self):
        studio = ticket_apply.PermissionStudio(303)
        labels = {item.label for item in studio.children if hasattr(item, "label")}
        self.assertTrue({"Clear Ticket Manager", "Clear Apply Manager", "Clear Report Manager"}.issubset(labels))

    def test_banner_studio_exposes_remove_controls(self):
        studio = ticket_apply.BannerStudio(303)
        labels = {item.label for item in studio.children if hasattr(item, "label")}
        self.assertTrue({"Remove Ticket Banner", "Remove Apply Banner"}.issubset(labels))

    def test_ticket_and_application_saved_results_use_animated_success(self):
        source = Path(ticket_apply.__file__).read_text(encoding="utf-8")
        for marker in ("Ticket Category Saved!", "Application Questions Saved!",
                       "Application Decision Saved!", "Ticket Claimed!", "Ticket Closed Successfully!"):
            with self.subTest(marker=marker):
                self.assertIn(marker, source)
        self.assertIn("await animate_interaction_success", source)

    def test_ticket_close_state_is_recovered_after_restart(self):
        with ticket_apply.connect() as con:
            con.execute(
                "INSERT INTO cutie_tickets(guild_id,channel_id,opener_id,created_at,status) VALUES(1,10,20,'now','closing')"
            )
        asyncio.run(ticket_apply.init_db())
        with ticket_apply.connect() as con:
            row = con.execute("SELECT status FROM cutie_tickets WHERE channel_id=10").fetchone()
        self.assertEqual(row["status"], "open")


if __name__ == "__main__":
    unittest.main()
