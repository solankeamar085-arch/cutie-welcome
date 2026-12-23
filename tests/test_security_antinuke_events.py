import unittest
import discord
import security_antinuke_events


class AntiNukeEventHandlerTests(unittest.TestCase):
    def test_audit_actions_cover_configured_detection_rules(self):
        self.assertEqual(set(security_antinuke_events.AUDIT_ACTIONS),
                         set(__import__("security_antinuke").RULES))
        self.assertTrue(all(isinstance(action, discord.AuditLogAction)
                            for action in security_antinuke_events.AUDIT_ACTIONS.values()))

    def test_destructive_actions_are_manual_review_only(self):
        self.assertTrue({"kick", "tempban", "ban", "strip_roles"} <=
                        security_antinuke_events.HIGH_IMPACT_MANUAL)
        self.assertFalse({"kick", "tempban", "ban", "strip_roles"} &
                         security_antinuke_events.AUTO_ACTIONS)

    def test_auto_actions_are_conservative(self):
        self.assertEqual(security_antinuke_events.AUTO_ACTIONS,
                         {"alert", "warn", "timeout", "quarantine"})


if __name__ == "__main__":
    unittest.main()
