import unittest

import cutie_ai


class PermissionAuditTests(unittest.TestCase):
    def test_image_prompt_validation_trims_and_accepts_normal_prompt(self):
        self.assertEqual(cutie_ai.validate_image_prompt("  a cute anime cat  "), "a cute anime cat")

    def test_image_prompt_validation_rejects_blank_prompt(self):
        with self.assertRaises(ValueError):
            cutie_ai.validate_image_prompt("   ")

    def test_image_prompt_validation_rejects_prompt_over_limit(self):
        with self.assertRaises(ValueError):
            cutie_ai.validate_image_prompt("x" * 1001)

    def test_audit_permission_registry_uses_all_discord_flags(self):
        names = cutie_ai._permission_flag_names()
        self.assertEqual(set(names), set(cutie_ai.discord.Permissions.VALID_FLAGS))
        self.assertIn("administrator", names)
        self.assertIn("manage_roles", names)
        self.assertIn("view_channel", names)

    def test_permission_report_splitter_preserves_every_line(self):
        report = "\n".join([f"channel-{index}-permission-row" for index in range(120)])
        chunks = cutie_ai.split_permission_report(report, limit=90)
        self.assertGreater(len(chunks), 1)
        self.assertEqual("\n".join(chunks), report)
        self.assertTrue(all(len(chunk) <= 90 for chunk in chunks))

    def test_permission_report_splitter_handles_single_long_line(self):
        report = "x" * 250
        chunks = cutie_ai.split_permission_report(report, limit=100)
        self.assertEqual("".join(chunks), report)
        self.assertTrue(all(len(chunk) <= 100 for chunk in chunks))


if __name__ == "__main__":
    unittest.main()
