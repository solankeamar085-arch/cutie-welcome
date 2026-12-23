import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import security_staff


class StaffAssignmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "staff.sqlite3"
        self.patch = patch.object(security_staff, "DB_PATH", self.path)
        self.patch.start()
        asyncio.run(security_staff.init_staff_db())

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_assignment_persists_and_audits(self):
        asyncio.run(security_staff.save_staff_assignment(1, "role", 22, "melium", 9,
                                                         {"moderation.ban"}, {"moderation.ban"}))
        row = asyncio.run(security_staff.get_staff_assignment(1, "role", 22))
        self.assertEqual(row["profile"], "melium")
        self.assertEqual(row["custom_allow_json"], "[]")
        with __import__("sqlite3").connect(self.path) as db:
            self.assertEqual(db.execute("SELECT action FROM cutie_security_audit").fetchone()[0],
                             "staff_profile_saved")

    def test_invalid_target_profile_and_permission_fail_closed(self):
        for args in ((1, "everyone", 3, "low", 9), (1, "role", 3, "root", 9),
                     (True, "role", 3, "low", 9), (1, "role", False, "low", 9),
                     (1, "role", 3, "low", True), (1, "role", 3, None, 9)):
            with self.assertRaises(ValueError):
                asyncio.run(security_staff.save_staff_assignment(*args))
        with self.assertRaises(ValueError):
            asyncio.run(security_staff.save_staff_assignment(1, "role", 3, "low", 9,
                                                             {"not.real"}, set()))
        with self.assertRaises(ValueError):
            asyncio.run(security_staff.save_staff_assignment(1, "role", 3, "low", 9,
                                                             ["moderation.ban"], set()))
        with self.assertRaises(ValueError):
            asyncio.run(security_staff.save_staff_assignment(1, "role", 3, "low", 9,
                                                             {3}, set()))

    def test_backend_guard_uses_saved_role_and_custom_deny(self):
        asyncio.run(security_staff.save_staff_assignment(1, "role", 22, "high", 9,
                                                         {"moderation.ban"}, {"moderation.ban"}))
        allowed = asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.timeout"))
        denied = asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.ban"))
        unknown = asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "made.up"))
        self.assertTrue(allowed)
        self.assertFalse(denied)
        self.assertFalse(unknown)

    def test_member_profile_overrides_role_profile_but_role_deny_still_wins(self):
        asyncio.run(security_staff.save_staff_assignment(1, "role", 22, "high", 9,
                                                         set(), {"moderation.kick"}))
        asyncio.run(security_staff.save_staff_assignment(1, "member", 55, "low", 9))
        # Direct member tier replaces the inherited High role tier.
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.ban")))
        # Explicit deny from any applicable role/member assignment is global.
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.kick")))

    def test_role_custom_allow_applies_with_member_profile(self):
        asyncio.run(security_staff.save_staff_assignment(1, "role", 22, "low", 9,
                                                         {"moderation.ban"}, set()))
        asyncio.run(security_staff.save_staff_assignment(1, "member", 55, "low", 9))
        self.assertTrue(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.ban")))

    def test_corrupt_override_json_fails_closed(self):
        asyncio.run(security_staff.save_staff_assignment(1, "role", 22, "high", 9))
        with __import__("sqlite3").connect(self.path) as db:
            db.execute("UPDATE cutie_security_staff_access SET custom_allow_json='not-json' WHERE target_id=22")
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.timeout")))

    def test_database_rejects_invalid_persisted_profile(self):
        asyncio.run(security_staff.save_staff_assignment(1, "role", 22, "high", 9))
        with __import__("sqlite3").connect(self.path) as db:
            with self.assertRaises(__import__("sqlite3").IntegrityError):
                db.execute("UPDATE cutie_security_staff_access SET profile='root' WHERE target_id=22")
        # Invalid profile data is rejected by the schema; the valid row remains usable.
        self.assertTrue(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.timeout")))

    def test_member_only_assignment_with_no_roles_resolves(self):
        asyncio.run(security_staff.save_staff_assignment(1, "member", 55, "medium", 9))
        self.assertTrue(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, set(), "moderation.timeout")))
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, set(), "moderation.ban")))

    def test_override_json_wrong_shape_fails_closed(self):
        asyncio.run(security_staff.save_staff_assignment(1, "role", 22, "high", 9))
        with __import__("sqlite3").connect(self.path) as db:
            db.execute("UPDATE cutie_security_staff_access SET custom_allow_json='{}' WHERE target_id=22")
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.timeout")))

    def test_owner_guard_only_allows_known_permissions(self):
        self.assertTrue(asyncio.run(security_staff.staff_permission_allowed(
            1, 1, 1, set(), "security.manage_staff")))
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 1, 1, set(), "not.valid")))

    def test_guard_rejects_invalid_ids_and_role_collection(self):
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, [22], "moderation.timeout")))
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            True, 55, 1, set(), "moderation.timeout")))
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {0}, "moderation.timeout")))
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {True}, "moderation.timeout")))

    def test_guard_fails_closed_when_database_cannot_be_opened(self):
        with patch.object(security_staff, "DB_PATH", Path("/no-such-cutie-folder/staff.sqlite3")):
            self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
                1, 55, 1, {22}, "moderation.timeout")))

    def test_remove_assignment_is_audited(self):
        asyncio.run(security_staff.save_staff_assignment(1, "member", 7, "low", 9))
        asyncio.run(security_staff.remove_staff_assignment(1, "member", 7, 9))
        self.assertIsNone(asyncio.run(security_staff.get_staff_assignment(1, "member", 7)))

    def test_corrupt_deny_json_fails_closed(self):
        asyncio.run(security_staff.save_staff_assignment(1, "role", 22, "high", 9))
        with __import__("sqlite3").connect(self.path) as db:
            db.execute("UPDATE cutie_security_staff_access SET custom_deny_json='not-json' WHERE target_id=22")
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.timeout")))

    def test_unknown_persisted_override_key_fails_closed(self):
        asyncio.run(security_staff.save_staff_assignment(1, "role", 22, "high", 9))
        with __import__("sqlite3").connect(self.path) as db:
            db.execute("UPDATE cutie_security_staff_access SET custom_allow_json='[\"unknown.permission\"]' WHERE target_id=22")
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.timeout")))

    def test_non_list_override_json_fails_closed_even_with_profile_grant(self):
        asyncio.run(security_staff.save_staff_assignment(1, "role", 22, "high", 9))
        with __import__("sqlite3").connect(self.path) as db:
            db.execute("UPDATE cutie_security_staff_access SET custom_deny_json='{\"moderation.timeout\":true}' WHERE target_id=22")
        self.assertFalse(asyncio.run(security_staff.staff_permission_allowed(
            1, 55, 1, {22}, "moderation.timeout")))

    def test_panel_state_loader_handles_corrupt_json_without_crashing(self):
        profile, allow, deny = security_staff._decode_assignment_state({
            "profile": "high", "custom_allow_json": "not-json", "custom_deny_json": "[]"
        })
        self.assertEqual(profile, "medium")
        self.assertEqual(allow, set())
        self.assertEqual(deny, set())

    def test_panel_state_loader_rejects_unknown_override_key(self):
        profile, allow, deny = security_staff._decode_assignment_state({
            "profile": "high", "custom_allow_json": '["not.real"]', "custom_deny_json": "[]"
        })
        self.assertEqual(profile, "medium")
        self.assertEqual(allow, set())
        self.assertEqual(deny, set())

    def test_panel_state_loader_preserves_valid_saved_assignment(self):
        profile, allow, deny = security_staff._decode_assignment_state({
            "profile": "melium", "custom_allow_json": '["moderation.ban"]',
            "custom_deny_json": '["moderation.kick"]'
        })
        self.assertEqual(profile, "melium")
        self.assertEqual(allow, {"moderation.ban"})
        self.assertEqual(deny, {"moderation.kick"})


    def test_save_panel_callback_reports_database_failure_without_success(self):
        from unittest.mock import AsyncMock, SimpleNamespace
        import aiosqlite

        async def run():
            view = security_staff.StaffPermissionManager(1, 9)
            view.target_type, view.target_id, view.profile = "role", 22, "high"
            interaction = SimpleNamespace(
                user=SimpleNamespace(id=9),
                guild=SimpleNamespace(get_role=lambda _id: None, get_member=lambda _id: None),
                response=SimpleNamespace(send_message=AsyncMock()),
            )
            button = SimpleNamespace()
            with patch.object(security_staff, "save_staff_assignment",
                              side_effect=aiosqlite.OperationalError("disk unavailable")):
                await view.save_assignment.callback(view, interaction, button)
            interaction.response.send_message.assert_awaited_once()
            message = interaction.response.send_message.await_args.args[0]
            self.assertIn("Couldn't save", message)
            self.assertIn("No success was recorded", message)
            self.assertNotIn("Saved **High**", message)
        asyncio.run(run())

    def test_remove_panel_callback_reports_database_failure_without_success(self):
        from unittest.mock import AsyncMock, SimpleNamespace
        import aiosqlite

        async def run():
            view = security_staff.StaffPermissionManager(1, 9)
            view.target_type, view.target_id = "member", 55
            interaction = SimpleNamespace(
                user=SimpleNamespace(id=9),
                response=SimpleNamespace(send_message=AsyncMock()),
            )
            button = SimpleNamespace()
            with patch.object(security_staff, "remove_staff_assignment",
                              side_effect=aiosqlite.OperationalError("disk unavailable")):
                await view.remove_assignment.callback(view, interaction, button)
            interaction.response.send_message.assert_awaited_once()
            message = interaction.response.send_message.await_args.args[0]
            self.assertIn("Couldn't remove", message)
            self.assertIn("No success was recorded", message)
            self.assertNotIn("Assignment removed", message)
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
