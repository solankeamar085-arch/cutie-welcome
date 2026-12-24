import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from security import EveryoneHereTagPanel, EveryoneHereTagToggleModal
from security_whitelist_ui import WhitelistPanel


class EveryoneHereTagPanelTests(unittest.IsolatedAsyncioTestCase):
    async def test_whitelist_panel_is_opened_on_everyone_here_category(self):
        panel = WhitelistPanel(1, 2, category="everyone_here")
        self.assertEqual(panel.category, "everyone_here")
        self.assertTrue(any(option.value == "everyone_here" and option.default for option in panel.category_select.options))

    async def test_toggle_modal_saves_enabled_state_preserving_rule_config(self):
        modal = EveryoneHereTagToggleModal(1, 2, {"enabled": False})
        modal.enabled._value = "ON"
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=1, owner_id=2),
            guild_id=1,
            user=SimpleNamespace(id=2, roles=[]),
            response=SimpleNamespace(send_message=AsyncMock(), is_done=lambda: False),
        )
        config = {"enabled": False, "punishments": ["alert", "delete_message", "timeout"], "timeout_seconds": 300}
        with patch("security_staff.staff_permission_allowed", new=AsyncMock(return_value=True)), \
             patch("security_automod.get_automod_config", new=AsyncMock(return_value=config)), \
             patch("security_automod.save_automod_config", new=AsyncMock(return_value={**config, "enabled": True})) as save:
            await modal.on_submit(interaction)
        save.assert_awaited_once()
        self.assertTrue(save.await_args.args[2]["enabled"])
        self.assertEqual(save.await_args.args[2]["punishments"], config["punishments"])
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("ON", interaction.response.send_message.await_args.args[0])

    async def test_invalid_toggle_does_not_save(self):
        modal = EveryoneHereTagToggleModal(1, 2, {"enabled": False})
        modal.enabled._value = "maybe"
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=1, owner_id=2), guild_id=1,
            user=SimpleNamespace(id=2, roles=[]),
            response=SimpleNamespace(send_message=AsyncMock(), is_done=lambda: False),
        )
        with patch("security_staff.staff_permission_allowed", new=AsyncMock(return_value=True)), \
             patch("security_automod.save_automod_config", new=AsyncMock()) as save:
            await modal.on_submit(interaction)
        save.assert_not_awaited()
        self.assertIn("ON or OFF", interaction.response.send_message.await_args.args[0])


if __name__ == "__main__":
    unittest.main()
