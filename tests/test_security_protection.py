"""Unit tests for CUTIE Protection scanner's safe scope and report output."""
import unittest
from unittest.mock import MagicMock
import security_protection as protection


class ProtectionScannerTests(unittest.TestCase):
    def test_ignores_everyone_and_managed_roles(self):
        guild = MagicMock()
        everyone = MagicMock()
        everyone.is_default.return_value = True
        everyone.managed = False
        managed = MagicMock()
        managed.is_default.return_value = False
        managed.managed = True
        guild.roles = [everyone, managed]
        guild.channels = []
        guild.me = None
        self.assertEqual(protection.scan_guild(guild), [])

    def test_finds_dangerous_role_permission_and_identifies_source(self):
        guild = MagicMock()
        role = MagicMock()
        role.id = 123
        role.name = "Admin Helper"
        role.mention = "<@&123>"
        role.is_default.return_value = False
        role.managed = False
        role.permissions.administrator = False
        role.permissions.manage_guild = True
        for key in protection.DANGEROUS_ROLE_PERMISSIONS:
            if key != "manage_guild":
                setattr(role.permissions, key, False)
        guild.roles = [role]
        guild.channels = []
        guild.me = None
        findings = protection.scan_guild(guild)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].permission, "manage_guild")
        self.assertEqual(findings[0].source, "server role permission")
        self.assertEqual(findings[0].severity, "HIGH")

    def test_report_limits_fields_and_dangerous_only_filter(self):
        guild = MagicMock()
        guild.name = "Test Server"
        findings = [
            protection.Finding(str(i), "Role", i, f"R{i}", "manage_messages",
                              "MEDIUM", "server role permission", "detail", "fix")
            for i in range(15)
        ]
        embed = protection._report_embed(guild, findings, dangerous_only=True)
        self.assertIn("Findings: **0**", embed.description)
        embed = protection._report_embed(guild, findings)
        self.assertEqual(len(embed.fields), 12)
        self.assertIn("Showing first 12", embed.footer.text)


if __name__ == "__main__":
    unittest.main()
