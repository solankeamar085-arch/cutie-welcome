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


if __name__ == "__main__":
    unittest.main()
