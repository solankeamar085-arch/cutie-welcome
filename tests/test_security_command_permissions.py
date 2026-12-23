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
                await security.moderate_member(interaction, target, "ban", "Denied test")

            staff_check.assert_awaited_once()
            execute.assert_not_awaited()
            interaction.response.defer.assert_not_awaited()
            interaction.response.send_message.assert_awaited_once()
            sent = interaction.response.send_message.await_args
            self.assertIn("staff profile does not allow", sent.args[0])
            self.assertTrue(sent.kwargs["ephemeral"])

        asyncio.run(run())

    def test_case_permission_denial_stops_before_staff_check_or_action(self):
        async def run():
            interaction = MagicMock()
            interaction.guild.id = 123
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.send_message = AsyncMock()
            target = MagicMock()

            with patch.object(security, "_case_permission", AsyncMock(return_value=False)) as case_check, \
                 patch("security_staff.staff_permission_allowed", AsyncMock()) as staff_check, \
                 patch("security_moderation.execute_member_action", AsyncMock()) as execute:
                await security.moderate_member(interaction, target, "kick", "Denied test")

            case_check.assert_awaited_once()
            staff_check.assert_not_awaited()
            execute.assert_not_awaited()
            interaction.response.send_message.assert_awaited_once()
            self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
