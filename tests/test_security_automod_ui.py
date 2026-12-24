import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from security_automod_ui import AutomodConfigPanel, AutomodConfigModal


CONFIG = {
    "enabled": False, "threshold": 5, "window_seconds": 10,
    "timeout_seconds": 300, "punishments": ["alert"],
    "max_mentions": 5, "max_caps_percent": 75, "words": [], "allowed_domains": [], "alert_channel_id": None,
}


class AutomodPanelAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_panel_opener_can_interact(self):
        view = AutomodConfigPanel(guild_id=123, user_id=456)
        interaction = SimpleNamespace(
            guild_id=123,
            guild=SimpleNamespace(owner_id=1),
            user=SimpleNamespace(id=789, guild_permissions=SimpleNamespace(manage_guild=True)),
            response=SimpleNamespace(send_message=AsyncMock()),
        )
        allowed = await view.interaction_check(interaction)
        self.assertFalse(allowed)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("opened this Automod panel", interaction.response.send_message.await_args.args[0])

    def make_modal_interaction(self, user_id=456, guild_id=123, manage_guild=True):
        return SimpleNamespace(
            guild_id=guild_id,
            guild=SimpleNamespace(id=guild_id, owner_id=1),
            user=SimpleNamespace(id=user_id, guild_permissions=SimpleNamespace(manage_guild=manage_guild), roles=[]),
            response=SimpleNamespace(send_message=AsyncMock(), is_done=lambda: False),
        )

    def make_modal(self, panel, section="basic"):
        return AutomodConfigModal(panel, "spam", dict(CONFIG), section)

    async def test_basic_modal_respects_discord_five_input_limit(self):
        modal = self.make_modal(AutomodConfigPanel(guild_id=123, user_id=456))
        self.assertEqual(len(modal.children), 5)

    async def test_advanced_modal_respects_discord_five_input_limit(self):
        modal = self.make_modal(AutomodConfigPanel(guild_id=123, user_id=456), "advanced")
        self.assertEqual(len(modal.children), 5)

    async def test_modal_submit_rejects_non_opener(self):
        panel = AutomodConfigPanel(guild_id=123, user_id=456)
        modal = self.make_modal(panel)
        interaction = self.make_modal_interaction(user_id=789)
        await modal.on_submit(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("Only the staff member", interaction.response.send_message.await_args.args[0])

    async def test_modal_submit_rejects_wrong_guild(self):
        panel = AutomodConfigPanel(guild_id=123, user_id=456)
        modal = self.make_modal(panel)
        interaction = self.make_modal_interaction(guild_id=999)
        await modal.on_submit(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("another server", interaction.response.send_message.await_args.args[0])

    async def test_modal_submit_rejects_missing_staff_profile_permission(self):
        panel = AutomodConfigPanel(guild_id=123, user_id=456)
        modal = self.make_modal(panel)
        interaction = self.make_modal_interaction(manage_guild=False)
        await modal.on_submit(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("staff profile", interaction.response.send_message.await_args.args[0])

    async def test_modal_submit_rechecks_staff_profile_permission(self):
        panel = AutomodConfigPanel(guild_id=123, user_id=456)
        modal = self.make_modal(panel)
        interaction = self.make_modal_interaction()
        with patch("security_automod_ui.staff_permission_allowed", new=AsyncMock(return_value=False)):
            await modal.on_submit(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("staff profile", interaction.response.send_message.await_args.args[0])

    async def test_basic_settings_reports_database_load_failure(self):
        panel = AutomodConfigPanel(guild_id=123, user_id=456)
        panel.selected_rule = "spam"
        interaction = SimpleNamespace(response=SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock()))
        with patch("security_automod_ui.get_automod_config", new=AsyncMock(side_effect=RuntimeError("db down"))):
            await panel.basic_settings.callback(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("couldn't be loaded", interaction.response.send_message.await_args.args[0])
        interaction.response.send_modal.assert_not_awaited()

    async def test_advanced_settings_reports_database_load_failure(self):
        panel = AutomodConfigPanel(guild_id=123, user_id=456)
        panel.selected_rule = "spam"
        interaction = SimpleNamespace(response=SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock()))
        with patch("security_automod_ui.get_automod_config", new=AsyncMock(side_effect=RuntimeError("db down"))):
            await panel.advanced_settings.callback(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("couldn't be loaded", interaction.response.send_message.await_args.args[0])
        interaction.response.send_modal.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()

    async def test_advanced_modal_exposes_alert_channel_setting(self):
        modal = self.make_modal(AutomodConfigPanel(guild_id=123, user_id=456), "advanced")
        labels = [item.label for item in modal.children]
        self.assertIn("Alert channel ID (blank = security log)", labels)
        self.assertEqual(len(modal.children), 5)
