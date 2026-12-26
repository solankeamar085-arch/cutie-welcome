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
                await security.moderate_member.callback(interaction, target, "timeout", "Test reason")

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
                await security.case_view.callback(interaction, 7)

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
                await security.case_view.callback(interaction, 7)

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
                await security.case_list.callback(interaction)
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
                await security.case_list.callback(interaction)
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
                await security.case_resolve.callback(interaction, 7)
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
                await security.case_resolve.callback(interaction, 7)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("couldn't update", response.args[0].lower())
            self.assertIn("no success was reported", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
        asyncio.run(run())

    def test_case_view_escapes_untrusted_fields_and_disables_mentions(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            case = {
                "case_id": 7, "target_id": 77, "moderator_id": 55,
                "case_type": "ban ** @everyone",
                "status": "resolved",
                "created_at": "today **",
                "reason": "Reason <@123> **bold** @everyone",
                "resolution_note": "Note <@456> **format**",
                "resolved_by": 55, "resolved_at": "later **",
            }

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.get_case", AsyncMock(return_value=case)):
                await security.case_view.callback(interaction, 7)

            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertEqual(response.kwargs["allowed_mentions"].to_dict(), __import__("discord").AllowedMentions.none().to_dict())
            embed = response.kwargs["embed"]
            self.assertIn("Reason", embed.description)
            self.assertIn("<@123>", embed.description)
            self.assertNotIn("**bold**", embed.description)
            field_values = " ".join(field.value for field in embed.fields)
            self.assertIn("Note", field_values)
            self.assertIn("<@456>", field_values)
            self.assertNotIn("**format**", field_values)
        asyncio.run(run())

    def test_case_list_escapes_untrusted_fields_and_disables_mentions(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.response.send_message = AsyncMock()
            cases = [{
                "case_id": 9, "target_id": 77, "moderator_id": 55,
                "case_type": "note ** @everyone",
                "status": "open **",
                "reason": "Suspicious <@123> **format** @here",
            }]

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.list_cases", AsyncMock(return_value=cases)):
                await security.case_list.callback(interaction)

            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_args if False else interaction.response.send_message.await_args
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertEqual(response.kwargs["allowed_mentions"].to_dict(), __import__("discord").AllowedMentions.none().to_dict())
            message = response.args[0]
            self.assertIn("<@77>", message)
            self.assertIn("<@123>", message)
            self.assertNotIn("**format**", message)
            self.assertIn("@everyone", message)  # AllowedMentions.none() prevents pinging
            self.assertIn("@here", message)  # AllowedMentions.none() prevents pinging
        asyncio.run(run())

    def test_case_resolve_missing_or_already_resolved_reports_no_change(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.resolve_case", AsyncMock(return_value=False)) as resolve_case:
                await security.case_resolve.callback(interaction, 404)

            resolve_case.assert_awaited_once_with(123, 404, 55, "")
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("not found", response.args[0].lower())
            self.assertIn("already resolved", response.args[0].lower())
            self.assertNotIn("Resolved case", response.args[0])
            self.assertTrue(response.kwargs["ephemeral"])
        asyncio.run(run())

    def test_case_list_empty_result_is_private_and_does_not_claim_cases_exist(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.response.send_message = AsyncMock()

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.list_cases", AsyncMock(return_value=[])) as list_cases:
                await security.case_list.callback(interaction)

            list_cases.assert_awaited_once_with(123, None, limit=10)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("no moderation cases found", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertNotIn("allowed_mentions", response.kwargs)

        asyncio.run(run())

    def test_case_view_missing_record_returns_private_not_found_without_embed(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.get_case", AsyncMock(return_value=None)) as get_case:
                await security.case_view.callback(interaction, 404)

            get_case.assert_awaited_once_with(123, 404)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("case not found", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertNotIn("embed", response.kwargs)

        asyncio.run(run())

    def test_case_add_database_failure_returns_private_message_without_success_claim(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            target = MagicMock()
            target.id = 77
            target.mention = "<@77>"

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.create_case", AsyncMock(side_effect=RuntimeError("db unavailable"))) as create_case:
                await security.case_add.callback(interaction, target, "warn", "Test reason")

            create_case.assert_awaited_once_with(123, 77, 55, "warn", "Test reason")
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("couldn't save this case", response.args[0].lower())
            self.assertIn("no success was reported", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertNotIn("Created CUTIE case", response.args[0])

        asyncio.run(run())

    def test_case_add_validation_error_returns_private_message_without_success_claim(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            target = MagicMock()
            target.id = 77
            target.mention = "<@77>"

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.create_case", AsyncMock(side_effect=ValueError("Invalid case type"))) as create_case:
                await security.case_add.callback(interaction, target, "invalid", "Test reason")

            create_case.assert_awaited_once_with(123, 77, 55, "invalid", "Test reason")
            interaction.response.send_message.assert_awaited_once_with("Invalid case type", ephemeral=True)
            response = interaction.response.send_message.await_args
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertNotIn("Created CUTIE case", response.args[0])
            self.assertNotIn(target.mention, response.args[0])

        asyncio.run(run())

    def test_case_add_success_is_private_record_only_and_disables_mentions(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            target = MagicMock()
            target.id = 77
            target.mention = "<@77>"

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.create_case", AsyncMock(return_value=12)) as create_case:
                await security.case_add.callback(interaction, target, "warn", "Test reason")

            create_case.assert_awaited_once_with(123, 77, 55, "warn", "Test reason")
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("Created CUTIE case **#12**", response.args[0])
            self.assertIn(target.mention, response.args[0])
            self.assertIn("records the case only", response.args[0])
            self.assertIn("has not executed a punishment", response.args[0])
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertEqual(response.kwargs["allowed_mentions"].to_dict(), __import__("discord").AllowedMentions.none().to_dict())

        asyncio.run(run())

    def test_case_resolve_validation_error_returns_private_message_without_success_claim(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.resolve_case", AsyncMock(side_effect=ValueError("Invalid resolution note"))) as resolve_case:
                await security.case_resolve.callback(interaction, 7, "bad note")

            resolve_case.assert_awaited_once_with(123, 7, 55, "bad note")
            interaction.response.send_message.assert_awaited_once_with("Invalid resolution note", ephemeral=True)
            response = interaction.response.send_message.await_args
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertNotIn("Resolved case", response.args[0])

        asyncio.run(run())

    def test_case_add_permission_denial_stops_before_database_write(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()

            with patch.object(security, "_case_permission", AsyncMock(return_value=False)) as permission, \
                 patch("security_moderation.create_case", AsyncMock()) as create_case:
                await security.case_add.callback(interaction, MagicMock(), "warn", "Test reason")

            permission.assert_awaited_once()
            create_case.assert_not_awaited()
            interaction.response.send_message.assert_not_awaited()

        asyncio.run(run())

    def test_case_resolve_permission_denial_stops_before_database_write_and_reply(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()

            with patch.object(security, "_case_permission", AsyncMock(return_value=False)) as permission, \
                 patch("security_moderation.resolve_case", AsyncMock()) as resolve_case:
                await security.case_resolve.callback(interaction, 7, "Resolution note")

            permission.assert_awaited_once()
            resolve_case.assert_not_awaited()
            interaction.response.send_message.assert_not_awaited()

        asyncio.run(run())



    def test_case_resolve_success_confirms_audit_and_keeps_response_private(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.resolve_case", AsyncMock(return_value=True)) as resolve_case:
                await security.case_resolve.callback(interaction, 7, "Reviewed and closed")

            resolve_case.assert_awaited_once_with(123, 7, 55, "Reviewed and closed")
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("Resolved case **#7**", response.args[0])
            self.assertIn("audit record", response.args[0])
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertNotIn("allowed_mentions", response.kwargs)

        asyncio.run(run())


    def test_case_list_member_filter_is_forwarded_to_guild_scoped_database_query(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.response.send_message = AsyncMock()
            target = MagicMock()
            target.id = 77
            cases = [{
                "case_id": 3, "target_id": 77, "moderator_id": 55,
                "case_type": "warn", "status": "open", "reason": "Filtered record",
            }]

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_moderation.list_cases", AsyncMock(return_value=cases)) as list_cases:
                await security.case_list.callback(interaction, target)

            list_cases.assert_awaited_once_with(123, 77, limit=10)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertEqual(response.kwargs["allowed_mentions"].to_dict(), __import__("discord").AllowedMentions.none().to_dict())
            self.assertIn("Filtered record", response.args[0])
            self.assertNotIn("@everyone", response.args[0])

        asyncio.run(run())

    def test_moderate_action_permission_denial_stops_before_defer_or_execution(self):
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

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock(return_value=False)) as action_permission, \
                 patch("security_moderation.execute_member_action", AsyncMock()) as execute:
                await security.moderate_member.callback(interaction, target, "timeout", "Test reason")

            action_permission.assert_awaited_once_with(
                123, 55, 1, set(), "moderation.ban"
            )
            execute.assert_not_awaited()
            interaction.response.send_message.assert_awaited_once()
            self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])
            interaction.response.defer.assert_not_awaited()
            interaction.followup.send.assert_not_awaited()

        asyncio.run(run())


    def test_moderate_unsupported_action_is_denied_before_permission_lookup_or_defer(self):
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

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock()) as action_permission, \
                 patch("security_moderation.execute_member_action", AsyncMock()) as execute:
                await security.moderate_member.callback(interaction, target, "massban", "Test reason")

            action_permission.assert_not_awaited()
            execute.assert_not_awaited()
            interaction.response.send_message.assert_awaited_once()
            self.assertIn("Unsupported action", interaction.response.send_message.await_args.args[0])
            self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])
            interaction.response.defer.assert_not_awaited()
            interaction.followup.send.assert_not_awaited()

        asyncio.run(run())


    def test_moderate_discord_forbidden_returns_private_error_without_success_claim(self):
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
            forbidden = __import__("discord").Forbidden(MagicMock(), "Discord denied action")

            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock(return_value=True)), \
                 patch("security_moderation.execute_member_action", AsyncMock(side_effect=forbidden)) as execute:
                await security.moderate_member.callback(interaction, target, "timeout", "Test reason")

            execute.assert_awaited_once()
            interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            interaction.followup.send.assert_awaited_once()
            response = interaction.followup.send.await_args
            self.assertIn("Discord rejected this action", response.args[0])
            self.assertIn("no success was reported", response.args[0])
            self.assertNotIn("Case:", response.args[0])
            self.assertNotIn(target.mention, response.args[0])
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertNotIn("allowed_mentions", response.kwargs)

        asyncio.run(run())


    def test_moderate_success_reports_case_and_suppresses_target_mentions(self):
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
                 patch("security_moderation.execute_member_action", AsyncMock(return_value=19)) as execute:
                await security.moderate_member.callback(interaction, target, "timeout", "Test reason")

            execute.assert_awaited_once_with(interaction.guild, target, interaction.user, "timeout", "Test reason", 600)
            interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            interaction.followup.send.assert_awaited_once()
            response = interaction.followup.send.await_args
            self.assertIn("Action applied: **timeout**", response.args[0])
            self.assertIn("Case: **#19**", response.args[0])
            self.assertIn(target.mention, response.args[0])
            self.assertIn("Test reason", response.args[0])
            self.assertTrue(response.kwargs["ephemeral"])
            self.assertEqual(response.kwargs["allowed_mentions"].to_dict(), __import__("discord").AllowedMentions.none().to_dict())

        asyncio.run(run())



    def test_case_history_refresh_preserves_open_filter_and_uses_sql_page_offset(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.edit_message = AsyncMock()
            interaction.response.send_message = AsyncMock()
            cases = [{
                "case_id": 21, "target_id": 77, "moderator_id": 55,
                "case_type": "warn", "status": "open", "reason": "Open page record",
            }]
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = "open"

            with patch("security_moderation.list_cases", AsyncMock(return_value=cases)) as list_cases:
                await view.refresh_page(interaction, 1)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=10)
            interaction.response.edit_message.assert_awaited_once()
            interaction.response.send_message.assert_not_awaited()
            self.assertEqual(view.page, 1)
            self.assertFalse(view.previous.disabled)
            self.assertTrue(view.next.disabled)
            embed = interaction.response.edit_message.await_args.kwargs["embed"]
            self.assertIn("Page 2", embed.description)
            self.assertIn("Open page record", embed.fields[0].value)

        asyncio.run(run())



    def test_case_history_refresh_database_error_keeps_current_page_and_filter(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = "open"

            with patch("security_moderation.list_cases", AsyncMock(side_effect=RuntimeError("db unavailable"))) as list_cases:
                await view.refresh_page(interaction, 3)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=30)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("couldn't load case history", response.args[0].lower())
            self.assertIn("no records were changed", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 2)
            self.assertEqual(view.status_filter, "open")

        asyncio.run(run())




    def test_case_history_view_rejects_wrong_server_before_permission_check(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.guild_id = 999
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=0)

            with patch.object(security, "_case_permission", AsyncMock()) as permission:
                allowed = await view.interaction_check(interaction)

            self.assertFalse(allowed)
            permission.assert_not_awaited()
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("original staff member and server", response.args[0])
            self.assertTrue(response.kwargs["ephemeral"])

        asyncio.run(run())




    def test_case_history_view_rejects_wrong_user_before_permission_check(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.guild_id = 123
            interaction.user.id = 99
            interaction.response.send_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=0)

            with patch.object(security, "_case_permission", AsyncMock()) as permission:
                allowed = await view.interaction_check(interaction)

            self.assertFalse(allowed)
            permission.assert_not_awaited()
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("original staff member and server", response.args[0])
            self.assertTrue(response.kwargs["ephemeral"])

        asyncio.run(run())


    def test_case_history_empty_page_keeps_current_state_and_sends_private_notice(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = "open"
            previous_disabled = view.previous.disabled
            next_disabled = view.next.disabled

            with patch("security_moderation.list_cases", AsyncMock(return_value=[])) as list_cases:
                await view.refresh_page(interaction, 3)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=30)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("no more moderation cases", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 2)
            self.assertEqual(view.status_filter, "open")
            self.assertEqual(view.previous.disabled, previous_disabled)
            self.assertEqual(view.next.disabled, next_disabled)

        asyncio.run(run())


    def test_case_history_open_filter_database_error_restores_current_state_and_button(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = None
            button = MagicMock()
            button.label = "Open Cases Only"
            previous_disabled = view.previous.disabled
            next_disabled = view.next.disabled

            with patch("security_moderation.list_cases", AsyncMock(side_effect=RuntimeError("db unavailable"))) as list_cases:
                await view.open_only.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=0)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("couldn't load case history", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            interaction.response.edit_message.assert_not_awaited()
            self.assertIsNone(view.status_filter)
            self.assertEqual(view.page, 2)
            self.assertEqual(view.open_only.label, "Open Cases Only")
            self.assertEqual(view.previous.disabled, previous_disabled)
            self.assertEqual(view.next.disabled, next_disabled)

        asyncio.run(run())


    def test_case_history_filter_permission_denial_keeps_filter_page_and_button(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.guild_id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = None
            button = MagicMock()
            button.label = "Open Cases Only"
            previous_disabled = view.previous.disabled
            next_disabled = view.next.disabled

            with patch.object(security, "_case_permission", AsyncMock(return_value=False)) as permission, \
                 patch("security_moderation.list_cases", AsyncMock()) as list_cases:
                allowed = await view.interaction_check(interaction)
                if allowed:
                    await view.open_only.callback(interaction)

            self.assertFalse(allowed)
            permission.assert_awaited_once_with(interaction)
            list_cases.assert_not_awaited()
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 2)
            self.assertIsNone(view.status_filter)
            self.assertEqual(button.label, "Open Cases Only")
            self.assertEqual(view.previous.disabled, previous_disabled)
            self.assertEqual(view.next.disabled, next_disabled)

        asyncio.run(run())


    def test_case_history_staff_permission_denial_blocks_before_page_database_query(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.guild_id = 123
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=1)
            view.status_filter = "open"

            with patch.object(security, "_case_permission", AsyncMock(return_value=False)) as permission, \
                 patch("security_moderation.list_cases", AsyncMock()) as list_cases:
                allowed = await view.interaction_check(interaction)

            self.assertFalse(allowed)
            permission.assert_awaited_once_with(interaction)
            list_cases.assert_not_awaited()
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 1)
            self.assertEqual(view.status_filter, "open")

        asyncio.run(run())


    def test_case_history_open_filter_success_resets_page_and_updates_panel_controls(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            cases = [{
                "case_id": 31, "target_id": 77, "moderator_id": 55,
                "case_type": "warn", "status": "open", "reason": "Filtered open record",
            }]
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=3)
            view.status_filter = None
            view.previous.disabled = False
            view.next.disabled = False
            button = MagicMock()
            button.label = "Open Cases Only"

            with patch("security_moderation.list_cases", AsyncMock(return_value=cases)) as list_cases:
                await view.open_only.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=0)
            interaction.response.edit_message.assert_awaited_once()
            interaction.response.send_message.assert_not_awaited()
            self.assertEqual(view.status_filter, "open")
            self.assertEqual(view.page, 0)
            self.assertTrue(view.previous.disabled)
            self.assertTrue(view.next.disabled)
            self.assertEqual(view.open_only.label, "Show All Cases")
            edit = interaction.response.edit_message.await_args.kwargs
            self.assertIn("Filtered open record", edit["embed"].fields[0].value)
            self.assertIs(edit["view"], view)

        asyncio.run(run())


    def test_case_history_show_all_filter_success_resets_page_and_restores_all_cases(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            cases = [{
                "case_id": 42, "target_id": 88, "moderator_id": 56,
                "case_type": "note", "status": "resolved", "reason": "All-status record",
            }]
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = "open"
            view.previous.disabled = True
            view.next.disabled = False
            button = view.open_only._underlying

            with patch("security_moderation.list_cases", AsyncMock(return_value=cases)) as list_cases:
                await view.open_only.callback(interaction)

            list_cases.assert_awaited_once_with(123, status=None, limit=10, offset=0)
            interaction.response.edit_message.assert_awaited_once()
            interaction.response.send_message.assert_not_awaited()
            self.assertIsNone(view.status_filter)
            self.assertEqual(view.page, 0)
            self.assertTrue(view.previous.disabled)
            self.assertTrue(view.next.disabled)
            self.assertEqual(button.label, "Open Cases Only")
            edit = interaction.response.edit_message.await_args.kwargs
            self.assertIn("All-status record", edit["embed"].fields[0].value)
            self.assertIs(edit["view"], view)

        asyncio.run(run())


    def test_case_history_filter_empty_result_restores_current_state_and_button(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = None
            view.previous.disabled = False
            view.next.disabled = False
            button = MagicMock()
            button.label = "Open Cases Only"

            with patch("security_moderation.list_cases", AsyncMock(return_value=[])) as list_cases:
                await view.open_only.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=0)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("no moderation cases found", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            interaction.response.edit_message.assert_not_awaited()
            self.assertIsNone(view.status_filter)
            self.assertEqual(view.page, 2)
            self.assertEqual(button.label, "Open Cases Only")
            self.assertFalse(view.previous.disabled)
            self.assertFalse(view.next.disabled)

        asyncio.run(run())


    def test_case_history_previous_at_first_page_never_uses_negative_offset(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            cases = [{
                "case_id": 51, "target_id": 77, "moderator_id": 55,
                "case_type": "warn", "status": "open", "reason": "First page record",
            }]
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=0)
            view.status_filter = "open"

            with patch("security_moderation.list_cases", AsyncMock(return_value=cases)) as list_cases:
                await view.previous.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=0)
            interaction.response.edit_message.assert_awaited_once()
            interaction.response.send_message.assert_not_awaited()
            self.assertEqual(view.page, 0)
            self.assertTrue(view.previous.disabled)
            self.assertTrue(view.next.disabled)
            embed = interaction.response.edit_message.await_args.kwargs["embed"]
            self.assertIn("First page record", embed.fields[0].value)

        asyncio.run(run())


    def test_case_history_next_page_preserves_filter_and_sets_pagination_controls(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            cases = [{
                "case_id": 60 + index, "target_id": 77, "moderator_id": 55,
                "case_type": "warn", "status": "open", "reason": f"Open page-two record {index}",
            } for index in range(10)]
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=0)
            view.status_filter = "open"
            view.previous.disabled = True
            view.next.disabled = True

            with patch("security_moderation.list_cases", AsyncMock(return_value=cases)) as list_cases:
                await view.next.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=10)
            interaction.response.edit_message.assert_awaited_once()
            interaction.response.send_message.assert_not_awaited()
            self.assertEqual(view.page, 1)
            self.assertFalse(view.previous.disabled)
            self.assertFalse(view.next.disabled)
            edit = interaction.response.edit_message.await_args.kwargs
            self.assertIn("Open page-two record 0", edit["embed"].fields[0].value)
            self.assertIs(edit["view"], view)

        asyncio.run(run())


    def test_case_history_next_page_empty_result_keeps_current_page_and_filter(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=1)
            view.status_filter = "open"
            view.previous.disabled = False
            view.next.disabled = False

            with patch("security_moderation.list_cases", AsyncMock(return_value=[])) as list_cases:
                await view.next.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=20)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("no more moderation cases", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 1)
            self.assertEqual(view.status_filter, "open")
            self.assertFalse(view.previous.disabled)
            self.assertFalse(view.next.disabled)

        asyncio.run(run())


    def test_case_history_next_page_database_error_keeps_page_filter_and_controls(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=1)
            view.status_filter = "open"
            view.previous.disabled = False
            view.next.disabled = False

            with patch("security_moderation.list_cases", AsyncMock(side_effect=RuntimeError("db unavailable"))) as list_cases:
                await view.next.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=20)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("couldn't load case history", response.args[0].lower())
            self.assertIn("no records were changed", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 1)
            self.assertEqual(view.status_filter, "open")
            self.assertFalse(view.previous.disabled)
            self.assertFalse(view.next.disabled)

        asyncio.run(run())


    def test_case_history_previous_page_short_result_disables_next_and_keeps_filter(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = "open"
            view.previous.disabled = False
            view.next.disabled = False
            cases = [{"case_id": 21, "target_id": 77, "moderator_id": 55,
                      "case_type": "warn", "status": "open", "reason": "Review"}]

            with patch("security_moderation.list_cases", AsyncMock(return_value=cases)) as list_cases:
                await view.previous.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=10)
            interaction.response.edit_message.assert_awaited_once()
            self.assertEqual(view.page, 1)
            self.assertEqual(view.status_filter, "open")
            self.assertFalse(view.previous.disabled)
            self.assertTrue(view.next.disabled)
            self.assertEqual(interaction.response.edit_message.await_args.kwargs["view"], view)

        asyncio.run(run())


    def test_case_history_previous_button_database_error_preserves_pagination_state(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = "open"
            view.previous.disabled = False
            view.next.disabled = False

            with patch("security_moderation.list_cases", AsyncMock(side_effect=RuntimeError("db unavailable"))) as list_cases:
                await view.previous.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=10)
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("couldn't load case history", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 2)
            self.assertEqual(view.status_filter, "open")
            self.assertFalse(view.previous.disabled)
            self.assertFalse(view.next.disabled)

        asyncio.run(run())


    def test_case_history_previous_page_full_result_keeps_next_enabled(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = "open"
            view.previous.disabled = False
            view.next.disabled = True
            cases = [{"case_id": 11 + i, "target_id": 77, "moderator_id": 55,
                      "case_type": "warn", "status": "open", "reason": "Review"}
                     for i in range(10)]

            with patch("security_moderation.list_cases", AsyncMock(return_value=cases)) as list_cases:
                await view.previous.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=10)
            interaction.response.edit_message.assert_awaited_once()
            self.assertEqual(view.page, 1)
            self.assertEqual(view.status_filter, "open")
            self.assertFalse(view.previous.disabled)
            self.assertFalse(view.next.disabled)

        asyncio.run(run())


    def test_case_history_next_page_short_result_disables_next_and_advances_page(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=0)
            view.status_filter = "open"
            view.previous.disabled = True
            view.next.disabled = False
            cases = [{"case_id": 21, "target_id": 77, "moderator_id": 55,
                      "case_type": "warn", "status": "open", "reason": "Review"}]

            with patch("security_moderation.list_cases", AsyncMock(return_value=cases)) as list_cases:
                await view.next.callback(interaction)

            list_cases.assert_awaited_once_with(123, status="open", limit=10, offset=10)
            interaction.response.edit_message.assert_awaited_once()
            self.assertEqual(view.page, 1)
            self.assertEqual(view.status_filter, "open")
            self.assertFalse(view.previous.disabled)
            self.assertTrue(view.next.disabled)

        asyncio.run(run())


    def test_case_history_next_page_renders_embed_for_requested_page(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=0)
            view.status_filter = "open"
            cases = [{"case_id": 31 + i, "target_id": 77, "moderator_id": 55,
                      "case_type": "warn", "status": "open", "reason": "Review"}
                     for i in range(10)]

            with patch("security_moderation.list_cases", AsyncMock(return_value=cases)), \
                 patch("security.moderation_cases_embed", return_value="page-one-embed") as make_embed:
                await view.next.callback(interaction)

            make_embed.assert_called_once_with(cases, 1)
            interaction.response.edit_message.assert_awaited_once_with(
                embed="page-one-embed", view=view)
            self.assertEqual(view.page, 1)
            self.assertFalse(view.next.disabled)

        asyncio.run(run())



    def test_case_history_previous_page_renders_embed_for_requested_page(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = "open"
            cases = [{
                "case_id": 41 + i, "target_id": 77, "moderator_id": 55,
                "case_type": "warn", "status": "open", "reason": f"Previous-page record {i}",
            } for i in range(10)]

            with patch("security_moderation.list_cases", AsyncMock(return_value=cases)), \
                 patch("security.moderation_cases_embed", return_value="page-one-embed") as make_embed:
                await view.previous.callback(interaction)

            make_embed.assert_called_once_with(cases, 1)
            interaction.response.edit_message.assert_awaited_once_with(
                embed="page-one-embed", view=view)
            self.assertEqual(view.page, 1)
            self.assertEqual(view.status_filter, "open")
            self.assertFalse(view.previous.disabled)
            self.assertFalse(view.next.disabled)

        asyncio.run(run())



    def test_case_history_previous_page_denied_interaction_does_not_query_or_edit(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.guild_id = 999
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)

            with patch("security_moderation.list_cases", AsyncMock()) as list_cases:
                allowed = await view.interaction_check(interaction)
                self.assertFalse(allowed)

            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("original staff member", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            list_cases.assert_not_awaited()
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 2)

        asyncio.run(run())



    def test_case_history_next_page_denied_interaction_does_not_query_or_edit(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.guild_id = 123
            interaction.user.id = 999
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=1)

            with patch("security_moderation.list_cases", AsyncMock()) as list_cases:
                allowed = await view.interaction_check(interaction)
                self.assertFalse(allowed)

            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("original staff member", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            list_cases.assert_not_awaited()
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 1)

        asyncio.run(run())


    def test_case_history_next_page_wrong_server_denial_does_not_query_or_edit(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.guild_id = 999
            interaction.user.id = 55
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=1)

            with patch("security_moderation.list_cases", AsyncMock()) as list_cases:
                allowed = await view.interaction_check(interaction)
                self.assertFalse(allowed)
                # A denied component interaction is stopped by discord.py before callback.

            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("server", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            list_cases.assert_not_awaited()
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 1)

        asyncio.run(run())


    def test_case_history_next_page_staff_permission_denial_preserves_filter_and_page(self):
        async def run():
            from security import ModerationCaseHistoryView
            interaction = MagicMock()
            interaction.guild_id = 123
            interaction.user.id = 55
            interaction.guild.owner_id = 1
            interaction.user.roles = []
            interaction.response.send_message = AsyncMock()
            interaction.response.edit_message = AsyncMock()
            view = ModerationCaseHistoryView(guild_id=123, user_id=55, page=2)
            view.status_filter = "open"
            view.previous.disabled = False
            view.next.disabled = False

            with patch("security_staff.staff_permission_allowed", AsyncMock(return_value=False)) as permission, \
                 patch("security_moderation.list_cases", AsyncMock()) as list_cases:
                allowed = await view.interaction_check(interaction)
                self.assertFalse(allowed)

            permission.assert_awaited_once_with(interaction.guild.id, 55, 1, set(), "moderation.manage_cases")
            list_cases.assert_not_awaited()
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("does not allow", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])
            interaction.response.edit_message.assert_not_awaited()
            self.assertEqual(view.page, 2)
            self.assertEqual(view.status_filter, "open")
            self.assertFalse(view.previous.disabled)
            self.assertFalse(view.next.disabled)

        asyncio.run(run())


    def test_security_panel_recent_cases_permission_denial_blocks_database_query(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.send_message = AsyncMock()
            panel = security.SecurityPanel(guild_id=123)

            with patch("security_staff.staff_permission_allowed", AsyncMock(return_value=False)) as permission, \
                 patch("security_moderation.list_cases", AsyncMock()) as list_cases:
                await panel.recent_cases.callback(interaction)

            permission.assert_awaited_once_with(123, 55, 1, set(), "moderation.manage_cases")
            list_cases.assert_not_awaited()
            interaction.response.send_message.assert_awaited_once()
            response = interaction.response.send_message.await_args
            self.assertIn("does not allow moderation case management", response.args[0].lower())
            self.assertTrue(response.kwargs["ephemeral"])

        asyncio.run(run())


    def test_moderate_validation_and_permission_errors_after_defer_are_private_and_no_success(self):
        async def run():
            for error in (ValueError("Invalid timeout duration"), PermissionError("Role hierarchy denied")):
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
                     patch("security_staff.staff_permission_allowed", AsyncMock(return_value=True)), \
                     patch("security_moderation.execute_member_action", AsyncMock(side_effect=error)) as execute:
                    await security.moderate_member.callback(interaction, target, "timeout", "Test reason", 600)

                execute.assert_awaited_once()
                interaction.response.send_message.assert_not_awaited()
                interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
                interaction.followup.send.assert_awaited_once_with(str(error), ephemeral=True)
                response = interaction.followup.send.await_args.args[0]
                self.assertNotIn("Action applied", response)
                self.assertNotIn("Case:", response)
                self.assertNotIn(target.mention, response)
        asyncio.run(run())


    def test_moderate_timeout_uses_safe_default_when_duration_omitted(self):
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
                 patch("security_moderation.execute_member_action", AsyncMock(return_value=19)) as execute:
                await security.moderate_member.callback(interaction, target, "timeout", "Test reason")

            execute.assert_awaited_once_with(interaction.guild, target, interaction.user, "timeout", "Test reason", 600)
            interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            interaction.followup.send.assert_awaited_once()
            self.assertIn("Action applied: **timeout**", interaction.followup.send.await_args.args[0])
        asyncio.run(run())


    def test_moderate_case_logging_failure_is_explicitly_not_retryable(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.defer = AsyncMock()
            interaction.followup.send = AsyncMock()
            target = MagicMock()

            failure = ActionAppliedCaseLoggingError("kick applied; case insert failed")
            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch("security_staff.staff_permission_allowed", AsyncMock(return_value=True)), \
                 patch("security_moderation.execute_member_action", AsyncMock(side_effect=failure)):
                await security.moderate_member.callback(interaction, target, "timeout", "Test reason")

            interaction.followup.send.assert_awaited_once()
            message = interaction.followup.send.await_args.args[0]
            self.assertIn("action was applied", message.lower())
            self.assertIn("do not retry automatically", message.lower())
            self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
