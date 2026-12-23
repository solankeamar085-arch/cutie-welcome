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
        self.assertFalse({"warn", "kick", "tempban", "ban", "strip_roles"} &
                         security_antinuke_events.AUTO_ACTIONS)
        self.assertIn("warn", security_antinuke_events.MANUAL_REVIEW_ACTIONS)

    def test_ordinary_role_addition_is_not_dangerous(self):
        class Role:
            def __init__(self, role_id, **permissions):
                self.id = role_id
                self.permissions = type("Permissions", (), permissions)()

        class Member:
            def __init__(self, roles):
                self.roles = roles

        before = Member([Role(1)])
        after = Member([Role(1), Role(2, send_messages=True, view_channel=True)])
        self.assertFalse(security_antinuke_events.has_dangerous_added_role(before, after))

    def test_new_role_with_moderation_power_is_dangerous(self):
        class Role:
            def __init__(self, role_id, **permissions):
                self.id = role_id
                self.permissions = type("Permissions", (), permissions)()

        class Member:
            def __init__(self, roles):
                self.roles = roles

        before = Member([Role(1)])
        after = Member([Role(1), Role(2, ban_members=True)])
        self.assertTrue(security_antinuke_events.has_dangerous_added_role(before, after))

    def test_auto_actions_are_conservative(self):
        self.assertEqual(security_antinuke_events.AUTO_ACTIONS,
                         {"alert", "timeout", "quarantine"})


if __name__ == "__main__":
    unittest.main()
