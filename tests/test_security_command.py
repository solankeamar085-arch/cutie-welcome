import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import security
from security_moderation import ActionAppliedCaseLoggingError


class ModerateCommandFailureTests(unittest.TestCase):
    def test_action_applied_case_save_failure_warns_not_to_retry(self):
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
            failure = ActionAppliedCaseLoggingError(
                "kick was applied but the case could not be saved"
            )

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock(return_value=True)), \
                 patch("security_moderation.execute_member_action", AsyncMock(side_effect=failure)):
                await security.moderate_member(interaction, target, "kick", "Test reason")

            interaction.followup.send.assert_awaited_once()
            message = interaction.followup.send.await_args.args[0]
            self.assertIn("Discord action was applied", message)
            self.assertIn("could not save its moderation case", message)
            self.assertIn("Do not retry automatically", message)
            self.assertNotIn(target.mention, message)
            self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

        asyncio.run(run())


    def test_case_view_permission_denial_stops_before_database_read(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()

            with patch.object(security, "_case_permission", AsyncMock(return_value=False)) as permission, \
                 patch("security_moderation.get_case", AsyncMock()) as get_case:
                await security.case_view(interaction, 7)

            permission.assert_awaited_once()
            get_case.assert_not_awaited()
            interaction.response.send_message.assert_not_awaited()

        asyncio.run(run())

    def test_case_view_database_error_returns_private_failure_without_success_claim(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.get_case", AsyncMock(side_effect=RuntimeError("db unavailable"))):
                await security.case_view(interaction, 7)

            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("couldn't load", response.args[0].lower())
            self.assertIn("logs", response.args[0].lower())
            self.assertNotIn("Case #7", response.args[0])
            self.assertTrue(response.kwargs["ephemeral"])

        asyncio.run(run())


    def test_case_list_permission_denial_stops_before_database_read(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.response.send_message = AsyncMock()
            with patch.object(security, "_case_permission", AsyncMock(return_value=False)) as permission, \
                 patch("security_moderation.list_cases", AsyncMock()) as list_cases:
                await security.case_list(interaction)
            permission.assert_awaited_once()
            list_cases.assert_not_awaited()
            interaction.response.send_message.assert_not_awaited()
        asyncio.run(run())

    def test_case_list_database_error_returns_private_failure(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.response.send_message = AsyncMock()
            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.list_cases", AsyncMock(side_effect=RuntimeError("db unavailable"))):
                await security.case_list(interaction)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("couldn't load", response.args[0].lower())
            self.assertIn("database logs", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
        asyncio.run(run())

    def test_case_resolve_permission_denial_stops_before_database_write(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            with patch.object(security, "_case_permission", AsyncMock(return_value=False)) as permission, \
                 patch("security_moderation.resolve_case", AsyncMock()) as resolve_case:
                await security.case_resolve(interaction, 7)
            permission.assert_awaited_once()
            resolve_case.assert_not_awaited()
            interaction.response.send_message.assert_not_awaited()
        asyncio.run(run())

    def test_case_resolve_database_error_returns_private_failure_without_success_claim(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.resolve_case", AsyncMock(side_effect=RuntimeError("db unavailable"))):
                await security.case_resolve(interaction, 7)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("couldn't update", response.args[0].lower())
            self.assertIn("no success was reported", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()


    def test_case_view_escapes_untrusted_fields_and_disables_mentions(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            case = {
                "case_id": 7, "target_id": 77, "moderator_id": 55,
                "case_type": "ban ** @everyone",
                "status": "resolved **",
                "created_at": "today **",
                "reason": "Reason <@123> **bold** @everyone",
                "resolution_note": "Note <@456> **format**",
                "resolved_by": 55, "resolved_at": "later **",
            }

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \\
                 patch("security_moderation.get_case", AsyncMock(return_value=case)):
                await security.case_view(interaction, 7)

            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertEqual(response.kwargs["allowed_mentions"], __import__("discord").AllowedMentions.none())
            embed = response.kwargs["embed"]
            self.assertIn("Reason", embed.description)
            self.assertIn("<@123>", embed.description)
            self.assertNotIn("**bold**", embed.description)
            field_values = " ".join(field.value for field in embed.fields)
            self.assertIn("<@456>", field_values)
            self.assertNotIn("**format**", field_values)
        asyncio.run(run())
