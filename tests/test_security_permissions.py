import unittest

from security_permissions import (
    HIGH, MELIUM, LOW, MEDIUM, PROFILE_PERMISSIONS, authorize_security_action,
    highest_profile, permission_in_profile, profile_permissions,
)


class SecurityPermissionProfileTests(unittest.TestCase):
    def test_quarantine_is_not_a_staff_profile(self):
        settings = {"quarantine_role_id": 10, "prime_security_role_id": 20,
                    "unbypassable_security_role_id": 30}
        self.assertIsNone(highest_profile([10], settings))
        self.assertFalse(permission_in_profile(None, "moderation.warn"))

    def test_profile_ladder_is_explicit_and_monotonic(self):
        self.assertTrue(PROFILE_PERMISSIONS[LOW] <= PROFILE_PERMISSIONS[MEDIUM])
        self.assertTrue(PROFILE_PERMISSIONS[MEDIUM] <= PROFILE_PERMISSIONS[MELIUM])
        self.assertTrue(PROFILE_PERMISSIONS[MELIUM] <= PROFILE_PERMISSIONS[HIGH])
        self.assertNotIn("moderation.ban", PROFILE_PERMISSIONS[MELIUM])
        self.assertIn("moderation.ban", PROFILE_PERMISSIONS[HIGH])
        self.assertNotIn("security.manage_staff", PROFILE_PERMISSIONS[HIGH])

    def test_high_role_wins_when_both_staff_roles_present(self):
        settings = {"prime_security_role_id": 20, "unbypassable_security_role_id": 30}
        self.assertEqual(highest_profile([20, 30], settings), HIGH)

    def test_owner_can_use_known_permission_and_unknown_is_denied(self):
        settings = {}
        access = authorize_security_action(guild_owner_id=1, member_id=1,
            member_role_ids=[], settings=settings, permission="security.manage_staff")
        self.assertTrue(access.allowed)
        unknown = authorize_security_action(guild_owner_id=1, member_id=2,
            member_role_ids=[], settings=settings, permission="made.up.permission")
        self.assertFalse(unknown.allowed)
        self.assertEqual(unknown.reason, "unknown_permission")

    def test_role_does_not_get_unconfigured_permissions(self):
        settings = {"prime_security_role_id": 20}
        access = authorize_security_action(guild_owner_id=1, member_id=2,
            member_role_ids=[20], settings=settings, permission="moderation.ban")
        self.assertFalse(access.allowed)
        self.assertEqual(access.profile, MELIUM)

    def test_unknown_profile_fails_closed(self):
        self.assertEqual(profile_permissions("admin"), frozenset())


if __name__ == "__main__":
    unittest.main()
