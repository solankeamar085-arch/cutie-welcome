import unittest
from types import SimpleNamespace

from security_scan import role_risks, cleaned_role_permissions


class SecurityScanTests(unittest.TestCase):
    def test_reports_only_enabled_high_impact_permissions(self):
        perms = SimpleNamespace(administrator=True, manage_guild=False, manage_roles=True,
            manage_channels=False, ban_members=False, kick_members=False, manage_webhooks=True)
        self.assertEqual(role_risks(perms), ["administrator", "manage_roles", "manage_webhooks"])

    def test_safe_role_has_no_risks(self):
        perms = SimpleNamespace(administrator=False, manage_guild=False, manage_roles=False,
            manage_channels=False, ban_members=False, kick_members=False, manage_webhooks=False)
        self.assertEqual(role_risks(perms), [])

    def test_missing_permission_attributes_are_treated_as_false(self):
        self.assertEqual(role_risks(SimpleNamespace()), [])

    def test_fix_removes_only_dangerous_permissions_and_preserves_others(self):
        import discord
        perms = discord.Permissions(administrator=True, manage_roles=True,
            manage_channels=True, ban_members=True, send_messages=True,
            view_channel=True, attach_files=True)
        fixed = cleaned_role_permissions(perms)
        self.assertFalse(fixed.administrator)
        self.assertFalse(fixed.manage_roles)
        self.assertFalse(fixed.manage_channels)
        self.assertFalse(fixed.ban_members)
        self.assertTrue(fixed.send_messages)
        self.assertTrue(fixed.view_channel)
        self.assertTrue(fixed.attach_files)

    def test_fix_does_not_change_low_medium_or_safe_permissions(self):
        import discord
        perms = discord.Permissions(send_messages=True, view_channel=True,
            read_message_history=True, manage_messages=True, mention_everyone=True)
        fixed = cleaned_role_permissions(perms)
        self.assertEqual(fixed.value, perms.value)


if __name__ == "__main__":
    unittest.main()
