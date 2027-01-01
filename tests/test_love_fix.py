import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

import love_fix


class ComparableRole:
    def __init__(self, *, default=False, managed=False, members=None):
        self.managed = managed
        self.members = members or []
        self._default = default

    def is_default(self):
        return self._default

    def __ge__(self, other):
        return False


class LoveFixPermissionTests(unittest.TestCase):
    def test_risky_permissions_detects_monitored_flags(self):
        role = SimpleNamespace(
            permissions=discord.Permissions(
                administrator=True,
                manage_guild=True,
                manage_roles=True,
                manage_channels=True,
                ban_members=True,
                kick_members=True,
                manage_webhooks=True,
            )
        )
        self.assertEqual(
            love_fix.risky_permissions(role),
            (
                "Administrator",
                "Manage Server",
                "Manage Roles / permission overrides",
                "Manage Channels",
                "Ban Members",
                "Kick Members",
                "Manage Webhooks",
            ),
        )

    def test_risky_permissions_ignores_unmonitored_permissions(self):
        role = SimpleNamespace(permissions=discord.Permissions(send_messages=True, view_channel=True))
        self.assertEqual(love_fix.risky_permissions(role), ())

    def test_protected_role_checks(self):
        guild = SimpleNamespace(owner_id=10, get_member=lambda _member_id: None)
        bot_member = SimpleNamespace(id=99, roles=[], top_role=ComparableRole())

        everyone = ComparableRole(default=True)
        self.assertEqual(
            love_fix.role_protection_reason(guild, everyone, bot_member),
            "@everyone is protected",
        )

        managed = ComparableRole(managed=True)
        self.assertEqual(
            love_fix.role_protection_reason(guild, managed, bot_member),
            "managed/integration role",
        )

        owner_role = ComparableRole(members=[SimpleNamespace(id=10)])
        self.assertIn("server owner", love_fix.role_protection_reason(guild, owner_role, bot_member))

        bot_role = ComparableRole(members=[bot_member])
        bot_member.roles.append(bot_role)
        self.assertIn("LOVE", love_fix.role_protection_reason(guild, bot_role, bot_member))

    def test_higher_role_is_protected(self):
        class HighRole(ComparableRole):
            def __ge__(self, other):
                return True

        guild = SimpleNamespace(owner_id=10, get_member=lambda _member_id: None)
        bot_member = SimpleNamespace(roles=[], top_role=ComparableRole())
        self.assertIn(
            "highest role",
            love_fix.role_protection_reason(guild, HighRole(), bot_member),
        )


class LoveFixPermissionEditTests(unittest.IsolatedAsyncioTestCase):
    async def test_settings_persist_per_guild(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "love-fix.sqlite3"
            with patch.object(love_fix, "DB_PATH", database):
                await love_fix.init_db()
                await love_fix.save_settings(123, auto_fix=True, log_channel_id=456, set_channel=True)
                await love_fix.save_settings(789, auto_fix=False)
                self.assertEqual(
                    await love_fix.get_settings(123),
                    {"auto_fix": True, "log_channel_id": 456, "last_scan_at": None},
                )
                self.assertEqual(
                    await love_fix.get_settings(789),
                    {"auto_fix": False, "log_channel_id": None, "last_scan_at": None},
                )

    async def test_clear_permissions_preserves_unrelated_flags(self):
        permissions = discord.Permissions(
            administrator=True,
            manage_roles=True,
            send_messages=True,
            view_channel=True,
        )
        role = SimpleNamespace(permissions=permissions, edit=AsyncMock())
        removed = await love_fix.clear_dangerous_permissions(role)

        self.assertEqual(
            removed,
            ("Administrator", "Manage Roles / permission overrides"),
        )
        edited = role.edit.await_args.kwargs["permissions"]
        self.assertFalse(edited.administrator)
        self.assertFalse(edited.manage_roles)
        self.assertTrue(edited.send_messages)
        self.assertTrue(edited.view_channel)


class LoveFixBatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_auto_fix_processes_two_roles_per_batch_and_reports_progress(self):
        roles = [
            SimpleNamespace(id=i, name=f"Role {i}", permissions=discord.Permissions(administrator=True))
            for i in range(1, 5)
        ]
        guild = SimpleNamespace(roles=roles, me=object(), id=55)
        progress = []

        async def record_progress(lines, processed, total):
            progress.append((processed, total, len(lines)))

        async def clear(role):
            return ("Administrator",)

        with patch.object(love_fix, "scan_roles", return_value=[
            (role, ("Administrator",)) for role in roles
        ]), \\
             patch.object(love_fix, "role_protection_reason", return_value=None), \\
             patch.object(love_fix, "clear_dangerous_permissions", side_effect=clear) as edit_role, \\
             patch.object(love_fix.asyncio, "sleep", new=AsyncMock()) as sleep:
            lines, findings = await love_fix.scan_and_report(
                guild, auto_fix=True, batch_size=2, batch_delay=0.25,
                progress_callback=record_progress
            )

        self.assertEqual(edit_role.await_count, 4)
        self.assertEqual(sleep.await_count, 1)
        self.assertEqual(progress, [(2, 4, 2), (4, 4, 4)])
        self.assertEqual(len(findings), 4)
        self.assertTrue(all("removed: Administrator" in line for line in lines))

    async def test_batch_rechecks_protection_before_each_role_edit(self):
        roles = [
            SimpleNamespace(id=1, name="Safe", permissions=discord.Permissions(administrator=True)),
            SimpleNamespace(id=2, name="Managed", permissions=discord.Permissions(administrator=True)),
        ]
        guild = SimpleNamespace(roles=roles, me=object(), id=55)
        checks = iter([None, "managed/integration role"])
        with patch.object(love_fix, "scan_roles", return_value=[
            (role, ("Administrator",)) for role in roles
        ]), \\
             patch.object(love_fix, "role_protection_reason", side_effect=lambda *_: next(checks)), \\
             patch.object(love_fix, "clear_dangerous_permissions", new=AsyncMock(return_value=("Administrator",))) as edit_role:
            lines, _ = await love_fix.scan_and_report(
                guild, auto_fix=True, batch_size=2, batch_delay=0
            )

        edit_role.assert_awaited_once_with(roles[0])
        self.assertIn("Skipped: managed/integration role", lines[1])


class LoveFixResponseTests(unittest.IsolatedAsyncioTestCase):
    async def test_auto_fix_response_omits_view_argument(self):
        interaction = SimpleNamespace(
            followup=SimpleNamespace(send=AsyncMock())
        )
        guild = SimpleNamespace()
        report = object()
        with patch.object(love_fix, "report_embed", return_value=report), \
             patch.object(love_fix, "send_log_report", new=AsyncMock()):
            await love_fix.send_fix_report(
                interaction, guild, ["fixed"], [], auto_fix=True
            )

        interaction.followup.send.assert_awaited_once_with(
            embed=report, ephemeral=True
        )
        self.assertNotIn("view", interaction.followup.send.await_args.kwargs)

    async def test_manual_mode_explains_when_all_roles_are_protected(self):
        interaction = SimpleNamespace(
            followup=SimpleNamespace(send=AsyncMock())
        )
        guild = SimpleNamespace(me=object())
        report = object()
        protected_role = object()
        with patch.object(love_fix, "report_embed", return_value=report) as make_report, \
             patch.object(love_fix, "role_protection_reason", return_value="managed/integration role"), \
             patch.object(love_fix, "send_log_report", new=AsyncMock()):
            await love_fix.send_fix_report(
                interaction,
                guild,
                ["🔒 **Example** — Administrator · Skipped: managed/integration role"],
                [(protected_role, ("Administrator",))],
                auto_fix=False,
            )

        self.assertEqual(make_report.call_count, 2)
        updated_lines = make_report.call_args.args[1]
        self.assertTrue(any("No approval buttons available" in line for line in updated_lines))
        interaction.followup.send.assert_awaited_once_with(
            embed=report, ephemeral=True
        )

    async def test_manual_mode_keeps_approval_view(self):
        interaction = SimpleNamespace(followup=SimpleNamespace(send=AsyncMock()))
        guild = SimpleNamespace(me=object())
        report = object()
        approval_view = object()
        eligible_role = object()
        with patch.object(love_fix, "report_embed", return_value=report), \\
             patch.object(love_fix, "role_protection_reason", return_value=None), \\
             patch.object(love_fix, "RoleApprovalView", return_value=approval_view), \\
             patch.object(love_fix, "send_log_report", new=AsyncMock()):
            await love_fix.send_fix_report(
                interaction, guild, ["approval needed"],
                [(eligible_role, ("Administrator",))], auto_fix=False
            )

        interaction.followup.send.assert_awaited_once_with(
            embed=report, view=approval_view, ephemeral=True
        )


if __name__ == "__main__":
    unittest.main()
