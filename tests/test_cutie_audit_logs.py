import unittest

import cutie_audit_logs


class CutieAuditLogTests(unittest.TestCase):
    def test_exactly_six_log_channels(self):
        self.assertEqual(len(cutie_audit_logs.CHANNELS), 6)

    def test_channel_names_are_unique_and_safe_slugged(self):
        names = [name for name, _ in cutie_audit_logs.CHANNELS.values()]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(name == name.lower() and " " not in name for name in names))

    def test_expected_log_categories_exist(self):
        self.assertEqual(
            set(cutie_audit_logs.CHANNELS),
            {"messages", "members", "voice", "moderation", "server", "cutie"},
        )

    def test_category_name_is_exact(self):
        self.assertEqual(cutie_audit_logs.CATEGORY_NAME, "CUTIE SECURITY LOGS")

    def test_log_text_sanitizes_mass_mentions_and_limits_length(self):
        value = cutie_audit_logs._safe_text("@everyone " + ("x" * 1000))
        self.assertNotIn("@everyone", value)
        self.assertIn("@\u200beveryone", value)
        self.assertLessEqual(len(value), cutie_audit_logs.MAX_TEXT + 10)


if __name__ == "__main__":
    unittest.main()
