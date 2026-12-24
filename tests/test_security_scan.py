import unittest
from types import SimpleNamespace

from security_scan import role_risks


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


if __name__ == "__main__":
    unittest.main()
