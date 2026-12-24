"""Unit tests for CUTIE Protection scanner's safe scope and report output."""
import unittest
from unittest.mock import MagicMock
import security_protection as protection


class ProtectionScannerTests(unittest.TestCase):
    def test_remediation_preflight_requires_fresh_manage_roles_for_bot_and_actor(self):
        bot_member = MagicMock()
        actor = MagicMock()
        bot_member.guild_permissions.manage_roles = True
        actor.guild_permissions.manage_roles = True
        self.assertTrue(protection._remediation_preflight(bot_member, actor))

        bot_member.guild_permissions.manage_roles = False
        self.assertFalse(protection._remediation_preflight(bot_member, actor))
        bot_member.guild_permissions.manage_roles = True
        actor.guild_permissions.manage_roles = False
        self.assertFalse(protection._remediation_preflight(bot_member, actor))
        self.assertFalse(protection._remediation_preflight(None, actor))

    def test_role_fix_requires_target_below_bot_and_actor_hierarchy(self):
        class FakeRole:
            def __init__(self, position, default=False, managed=False):
                self.position = position
                self.default = default
                self.managed = managed
            def is_default(self):
                return self.default
            def __lt__(self, other):
                return self.position < other.position

        bot_top = FakeRole(10)
        actor_top = FakeRole(8)
        self.assertTrue(protection._role_hierarchy_allows_edit(FakeRole(5), bot_top, actor_top))
        self.assertFalse(protection._role_hierarchy_allows_edit(FakeRole(9), bot_top, actor_top))
        self.assertFalse(protection._role_hierarchy_allows_edit(FakeRole(10), bot_top, FakeRole(12)))
        self.assertFalse(protection._role_hierarchy_allows_edit(FakeRole(1, default=True), bot_top, actor_top))
        self.assertFalse(protection._role_hierarchy_allows_edit(FakeRole(1, managed=True), bot_top, actor_top))

    def test_ignores_everyone_and_managed_roles(self):
        guild = MagicMock()
        everyone = MagicMock()
        everyone.is_default.return_value = True
        everyone.managed = False
        for key in protection.DANGEROUS_ROLE_PERMISSIONS:
            setattr(everyone.permissions, key, False)
        managed = MagicMock()
        managed.is_default.return_value = False
        managed.managed = True
        guild.roles = [everyone, managed]
        guild.channels = []
        guild.me = None
        self.assertEqual(protection.scan_guild(guild), [])

    def test_reports_dangerous_base_everyone_permissions_as_read_only(self):
        guild = MagicMock()
        everyone = MagicMock(spec=__import__('discord').Role)
        everyone.id = 1
        everyone.name = '@everyone'
        everyone.mention = '@everyone'
        everyone.is_default.return_value = True
        everyone.managed = False
        everyone.permissions.administrator = False
        everyone.permissions.manage_guild = False
        everyone.permissions.manage_roles = False
        everyone.permissions.manage_channels = False
        everyone.permissions.manage_webhooks = False
        everyone.permissions.ban_members = False
        everyone.permissions.kick_members = False
        everyone.permissions.mention_everyone = True
        everyone.permissions.manage_messages = False
        guild.roles = [everyone]
        guild.channels = []
        guild.me = None
        findings = protection.scan_guild(guild)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].target_kind, '@everyone base role')
        self.assertEqual(findings[0].source, 'base @everyone permission')
        view = protection.ProtectionFixView(guild, findings, MagicMock(id=7))
        self.assertEqual(view.eligible, {})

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

    def test_scans_everyone_channel_overwrite_without_making_it_fix_eligible(self):
        guild = MagicMock()
        guild.roles = []
        guild.me = None
        everyone = MagicMock(spec=__import__('discord').Role)
        everyone.id = 1
        everyone.name = '@everyone'
        everyone.mention = '@everyone'
        everyone.is_default.return_value = True
        everyone.managed = False
        overwrite = MagicMock()
        overwrite.mention_everyone = True
        for key in protection.CHANNEL_DANGEROUS:
            if key != 'mention_everyone':
                setattr(overwrite, key, None)
        channel = MagicMock()
        channel.id = 55
        channel.name = 'general'
        channel.mention = '<#55>'
        channel.overwrites = {everyone: overwrite}
        guild.channels = [channel]
        findings = protection.scan_guild(guild)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].source, 'channel role override')
        self.assertEqual(findings[0].permission, 'mention_everyone')
        view = protection.ProtectionFixView(guild, findings, MagicMock(id=7))
        self.assertEqual(view.eligible, {})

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
        self.assertIn("first 12 of 15 findings", embed.footer.text)

    def test_report_discloses_fix_selector_limit_when_many_findings(self):
        guild = MagicMock()
        guild.name = "Test Server"
        findings = [
            protection.Finding(str(i), "Role", i, f"R{i}", "manage_guild",
                              "HIGH", "server role permission", "detail", "fix")
            for i in range(30)
        ]
        embed = protection._report_embed(guild, findings)
        self.assertIn("first 12 of 30 findings", embed.footer.text)
        self.assertIn("first 25 of 30 eligible role findings", embed.footer.text)

    def test_scanner_accepts_fresh_snapshot_inputs_instead_of_guild_cache(self):
        guild = MagicMock()
        guild.roles = []
        guild.channels = []
        guild.me = None
        fresh_role = MagicMock()
        fresh_role.id = 321
        fresh_role.name = "Fresh Moderator"
        fresh_role.mention = "<@&321>"
        fresh_role.is_default.return_value = False
        fresh_role.managed = False
        fresh_role.permissions.manage_guild = True
        for key in protection.DANGEROUS_ROLE_PERMISSIONS:
            if key != "manage_guild":
                setattr(fresh_role.permissions, key, False)
        findings = protection.scan_guild(guild, roles=[fresh_role], channels=[], bot_member=None)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].target_id, 321)
        self.assertEqual(findings[0].permission, "manage_guild")


if __name__ == "__main__":
    unittest.main()
