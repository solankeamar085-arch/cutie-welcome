import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import security


class ModerateCommandPermissionTests(unittest.TestCase):
    def test_staff_profile_denial_stops_before_defer_or_action(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.send_message = AsyncMock()
            interaction.response.defer = AsyncMock()
            interaction.followup.send = AsyncMock()
            target = MagicMock()
            target.mention = "<@77>"

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock(return_value=False)) as staff_check, \
                 patch("security_moderation.execute_member_action", AsyncMock()) as execute:
                await security.moderate_member.callback(interaction, target, "ban", "Denied test")

            staff_check.assert_awaited_once()
            execute.assert_not_awaited()
            interaction.response.defer.assert_not_awaited()
            interaction.response.send_message.assert_awaited_once()
            sent = interaction.response.send_message.await_args
            self.assertIn("staff profile does not allow", sent.args[0])
            self.assertTrue(sent.kwargs["ephemeral"])

        asyncio.run(run())

    def test_low_profile_warn_does_not_require_case_management_permission(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.defer = AsyncMock()
            interaction.followup.send = AsyncMock()
            target = MagicMock()
            target.mention = "<@77>"

            with patch("security_staff.staff_permission_allowed", AsyncMock(return_value=True)) as staff_check, \\
                 patch("security_moderation.execute_member_action", AsyncMock(return_value=12)) as execute:
                await security.moderate_member.callback(interaction, target, "warn", "Low profile warn test")

            staff_check.assert_awaited_once()
            self.assertEqual(staff_check.await_args.args[-1], "moderation.warn")
            execute.assert_awaited_once_with(interaction.guild, target, interaction.user, "warn", "Low profile warn test", None)
            interaction.response.defer.assert_awaited_once()
            interaction.followup.send.assert_awaited_once()

        asyncio.run(run())


    def test_unsupported_action_stops_before_staff_check_or_defer(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.send_message = AsyncMock()
            interaction.response.defer = AsyncMock()
            target = MagicMock()

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock()) as staff_check, \
                 patch("security_moderation.execute_member_action", AsyncMock()) as execute:
                await security.moderate_member.callback(interaction, target, "massban", "Denied test")

            staff_check.assert_not_awaited()
            execute.assert_not_awaited()
            interaction.response.defer.assert_not_awaited()
            interaction.response.send_message.assert_awaited_once()
            self.assertIn("Unsupported action", interaction.response.send_message.await_args.args[0])
            self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])

        asyncio.run(run())

    def test_timeout_without_duration_uses_safe_ten_minute_default(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.defer = AsyncMock()
            interaction.followup.send = AsyncMock()
            target = MagicMock()
            target.mention = "<@77>"

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock(return_value=True)), \
                 patch("security_moderation.execute_member_action", AsyncMock(return_value=42)) as execute:
                await security.moderate_member.callback(interaction, target, "timeout", "Test reason")

            execute.assert_awaited_once_with(interaction.guild, target, interaction.user, "timeout", "Test reason", 600)
            interaction.response.defer.assert_awaited_once()
            interaction.followup.send.assert_awaited_once()
            self.assertIn("Case: **#42**", interaction.followup.send.await_args.args[0])
            self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

        asyncio.run(run())

    def test_action_applied_but_case_save_failed_warns_not_to_retry(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.defer = AsyncMock()
            interaction.followup.send = AsyncMock()
            target = MagicMock()
            target.mention = "<@77>"

            from security_moderation import ActionAppliedCaseLoggingError
            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock(return_value=True)), \
                 patch("security_moderation.execute_member_action", AsyncMock(side_effect=ActionAppliedCaseLoggingError("action done, record failed"))) as execute:
                await security.moderate_member.callback(interaction, target, "ban", "Test reason")

            execute.assert_awaited_once()
            interaction.response.defer.assert_awaited_once()
            interaction.followup.send.assert_awaited_once()
            response = interaction.response # defer confirms initial response was acknowledged
            message = interaction.followup.send.await_args.args[0]
            self.assertIn("action was applied", message)
            self.assertIn("could not save its moderation case", message)
            self.assertIn("Do not retry automatically", message)
            self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

        asyncio.run(run())

    def test_discord_forbidden_action_returns_private_permission_guidance(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.defer = AsyncMock()
            interaction.followup.send = AsyncMock()
            target = MagicMock()
            target.mention = "<@77>"

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock(return_value=True)), \
                 patch("security_moderation.execute_member_action", AsyncMock(side_effect=discord.Forbidden(MagicMock(), "missing permission"))) as execute:
                await security.moderate_member.callback(interaction, target, "kick", "Test reason")

            execute.assert_awaited_once()
            interaction.response.defer.assert_awaited_once()
            interaction.followup.send.assert_awaited_once()
            message = interaction.followup.send.await_args.args[0]
            self.assertIn("Discord rejected this action", message)
            self.assertIn("permissions and role hierarchy", message)
            self.assertNotIn("Action applied", message)
            self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

        asyncio.run(run())

    def test_discord_http_error_returns_failure_guidance_without_success_claim(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.defer = AsyncMock()
            interaction.followup.send = AsyncMock()
            target = MagicMock()
            target.mention = "<@77>"

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock(return_value=True)), \
                 patch("security_moderation.execute_member_action", AsyncMock(side_effect=discord.HTTPException(MagicMock(), "API failure"))) as execute:
                await security.moderate_member.callback(interaction, target, "ban", "Test reason")

            execute.assert_awaited_once()
            interaction.response.defer.assert_awaited_once()
            interaction.followup.send.assert_awaited_once()
            message = interaction.followup.send.await_args.args[0]
            self.assertIn("Discord returned an error", message)
            self.assertIn("Check server logs", message)
            self.assertNotIn("Action applied", message)
            self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

        asyncio.run(run())

    def test_unexpected_moderation_error_returns_cautious_private_message(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.defer = AsyncMock()
            interaction.followup.send = AsyncMock()
            target = MagicMock()
            target.mention = "<@77>"

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock(return_value=True)), \
                 patch("security_moderation.execute_member_action", AsyncMock(side_effect=RuntimeError("unexpected"))) as execute:
                await security.moderate_member.callback(interaction, target, "kick", "Test reason")

            execute.assert_awaited_once()
            interaction.response.defer.assert_awaited_once()
            interaction.followup.send.assert_awaited_once()
            message = interaction.followup.send.await_args.args[0]
            self.assertIn("Unexpected moderation error", message)
            self.assertIn("before retrying", message)
            self.assertNotIn("Action applied", message)
            self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

        asyncio.run(run())

if __name__ == "__main__":
    unittest.main()
