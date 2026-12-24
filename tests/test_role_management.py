"""Unit tests for CUTIE's protected role-management panel helpers."""
import unittest
import discord
import role_management as roles


class RoleManagementSafetyTests(unittest.TestCase):
    def test_presets_never_grant_high_risk_permissions(self):
        forbidden = ("administrator", "manage_guild", "manage_roles", "manage_channels", "manage_webhooks", "mention_everyone")
        for preset_name, (_, permissions) in roles.SAFE_PRESETS.items():
            for permission in forbidden:
                self.assertFalse(getattr(permissions, permission), f"{preset_name} grants {permission}")

    def test_presets_are_explicit_and_known(self):
        self.assertEqual(set(roles.SAFE_PRESETS), {"none", "member", "helper", "moderator"})
        self.assertTrue(roles.SAFE_PRESETS["moderator"][1].ban_members)
        self.assertTrue(roles.SAFE_PRESETS["moderator"][1].kick_members)
        self.assertFalse(roles.SAFE_PRESETS["moderator"][1].administrator)

    def test_parse_color_accepts_six_digit_hex_with_or_without_hash(self):
        self.assertEqual(roles.parse_color("#ECA9D7").value, 0xECA9D7)
        self.assertEqual(roles.parse_color("00aAbB").value, 0x00AABB)

    def test_parse_color_rejects_invalid_hex(self):
        for value in ("red", "#FFF", "12345678", "#12GG56", ""):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    roles.parse_color(value)

    def test_everyone_and_managed_roles_are_not_editable(self):
        class FakeRole:
            def __init__(self, default=False, managed=False):
                self.default, self.managed = default, managed
            def is_default(self):
                return self.default
        self.assertFalse(roles.safe_role(FakeRole(default=True)))
        self.assertFalse(roles.safe_role(FakeRole(managed=True)))
        self.assertTrue(roles.safe_role(FakeRole()))

    def test_hierarchy_check_requires_manage_roles_and_target_below_bot(self):
        class FakeGuild:
            me = None
        class FakeMember:
            guild_permissions = type("Permissions", (), {"manage_roles": True})()
            top_role = type("Role", (), {"position": 10})()
        class FakeRole:
            def __init__(self, position):
                self.position = position
                self.managed = False
                self.default = False
            def is_default(self):
                return self.default
            def __lt__(self, other):
                return self.position < other.position
        guild = FakeGuild()
        guild.me = FakeMember()
        self.assertTrue(roles.bot_can_manage(guild, FakeRole(5)))
        self.assertFalse(roles.bot_can_manage(guild, FakeRole(10)))
        guild.me.guild_permissions.manage_roles = False
        self.assertFalse(roles.bot_can_manage(guild, FakeRole(5)))


if __name__ == "__main__":
    unittest.main()
