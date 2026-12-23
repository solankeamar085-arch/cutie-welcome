import unittest
from types import SimpleNamespace

from panel import configured_auto_roles


class FakeRole:
    def __init__(self, role_id, rank=1, default=False, managed=False):
        self.id = role_id
        self.rank = rank
        self.default = default
        self.managed = managed
        self.mention = f"<@&{role_id}>"

    def is_default(self):
        return self.default

    def __ge__(self, other):
        return self.rank >= other.rank


class FakeGuild:
    def __init__(self, roles, bot_rank=10):
        self.roles = {role.id: role for role in roles}
        self.me = SimpleNamespace(top_role=FakeRole(999, rank=bot_rank))

    def get_role(self, role_id):
        return self.roles.get(role_id)


class AutoRoleValidationTests(unittest.TestCase):
    def test_returns_existing_assignable_member_roles(self):
        low = FakeRole(101, rank=2)
        high = FakeRole(102, rank=8)
        guild = FakeGuild([low, high])
        roles, invalid = configured_auto_roles(
            guild, {"auto_member_role_ids": "101,102"}, "member"
        )
        self.assertEqual([role.id for role in roles], [101, 102])
        self.assertEqual(invalid, 0)

    def test_ignores_missing_malformed_default_managed_and_higher_roles(self):
        normal = FakeRole(101, rank=2)
        default = FakeRole(102, rank=0, default=True)
        managed = FakeRole(103, rank=3, managed=True)
        too_high = FakeRole(104, rank=10)
        guild = FakeGuild([normal, default, managed, too_high])
        roles, invalid = configured_auto_roles(
            guild, {"auto_bot_role_ids": "101,nope,999,102,103,104"}, "bot"
        )
        self.assertEqual([role.id for role in roles], [101])
        self.assertEqual(invalid, 5)

    def test_empty_role_setting_returns_no_roles(self):
        roles, invalid = configured_auto_roles(
            FakeGuild([]), {"auto_member_role_ids": ""}, "member"
        )
        self.assertEqual(roles, [])
        self.assertEqual(invalid, 0)


if __name__ == "__main__":
    unittest.main()
