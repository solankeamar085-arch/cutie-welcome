import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from security_antinuke import AntiNukeConfigView


class AntiNukePanelGuardTests(unittest.IsolatedAsyncioTestCase):
    def make_interaction(self, user_id=99, guild_id=1, owner_id=10):
        return SimpleNamespace(
            guild_id=guild_id,
            guild=SimpleNamespace(owner_id=owner_id),
            user=SimpleNamespace(id=user_id, roles=[]),
            response=SimpleNamespace(send_message=AsyncMock()),
        )

    async def test_panel_rejects_non_opener_even_if_staff_permission_exists(self):
        view = AntiNukeConfigView(1, 99)
        interaction = self.make_interaction(user_id=88)
        with patch("security_staff.staff_permission_allowed", new=AsyncMock(return_value=True)):
            allowed = await view.interaction_check(interaction)
        self.assertFalse(allowed)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("opened this AntiNuke panel", interaction.response.send_message.await_args.args[0])

    async def test_rule_select_reports_database_load_failure(self):
        view = AntiNukeConfigView(1, 99)
        interaction = SimpleNamespace(response=SimpleNamespace(send_message=AsyncMock()))
        # discord.py's callback reads values from the actual Select component
        # attached to the view, not from a separate mock object.
        view.rule_select._values = ["channel_delete"]
        with patch("security_antinuke.get_rule_config", new=AsyncMock(side_effect=RuntimeError("db offline"))):
            await view.rule_select.callback(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("couldn't be loaded", interaction.response.send_message.await_args.args[0])
        self.assertEqual(view.rule_key, "channel_delete")

    async def test_save_reports_database_failure_without_success_claim(self):
        view = AntiNukeConfigView(1, 99)
        interaction = SimpleNamespace(response=SimpleNamespace(send_message=AsyncMock()))
        with patch("security_antinuke.save_rule_config", new=AsyncMock(side_effect=RuntimeError("db offline"))):
            await view.save_rule.callback(interaction)
        interaction.response.send_message.assert_awaited_once()
        message = interaction.response.send_message.await_args.args[0]
        self.assertIn("save failed safely", message)
        self.assertNotIn("Saved **", message)


if __name__ == "__main__":
    unittest.main()
