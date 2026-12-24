import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, PropertyMock, patch

import discord
from security_whitelist_ui import WhitelistPanel, WhitelistTargetPicker


class WhitelistPickerGuardTests(unittest.IsolatedAsyncioTestCase):
    def make_interaction(self, user_id=456, guild_id=123):
        return SimpleNamespace(
            guild_id=guild_id,
            guild=SimpleNamespace(id=guild_id, owner_id=1),
            user=SimpleNamespace(id=user_id, roles=[]),
            response=SimpleNamespace(send_message=AsyncMock(), is_done=lambda: False),
        )

    def test_picker_snapshots_selected_category(self):
        panel = WhitelistPanel(guild_id=123, user_id=456)
        panel.category = "automod"
        picker = WhitelistTargetPicker(panel, "add", "role")
        panel.category = "antinuke"
        self.assertEqual(picker.category, "automod")

    def test_role_picker_uses_native_discord_role_select(self):
        panel = WhitelistPanel(guild_id=123, user_id=456)
        picker = WhitelistTargetPicker(panel, "add", "role")
        self.assertIsInstance(picker.children[0], discord.ui.RoleSelect)
        self.assertEqual(picker.children[0].max_values, 1)

    def test_member_picker_uses_native_discord_user_select(self):
        panel = WhitelistPanel(guild_id=123, user_id=456)
        picker = WhitelistTargetPicker(panel, "add", "member")
        self.assertIsInstance(picker.children[0], discord.ui.UserSelect)
        self.assertEqual(picker.children[0].max_values, 1)

    def test_panel_has_add_remove_member_and_role_buttons_without_id_modal(self):
        panel = WhitelistPanel(guild_id=123, user_id=456)
        labels = {child.label for child in panel.children if isinstance(child, discord.ui.Button)}
        self.assertTrue({"Add Member", "Add Role", "Remove Member", "Remove Role", "View Entries"} <= labels)
        self.assertFalse(any(isinstance(child, discord.ui.TextInput) for child in panel.children))

    async def test_picker_rejects_wrong_guild(self):
        panel = WhitelistPanel(guild_id=123, user_id=456)
        picker = WhitelistTargetPicker(panel, "add", "member")
        interaction = self.make_interaction(guild_id=999)
        self.assertFalse(await picker.interaction_check(interaction))
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("another server", interaction.response.send_message.await_args.args[0])

    async def test_picker_rejects_non_opener(self):
        panel = WhitelistPanel(guild_id=123, user_id=456)
        picker = WhitelistTargetPicker(panel, "add", "member")
        interaction = self.make_interaction(user_id=789)
        self.assertFalse(await picker.interaction_check(interaction))
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("opened this whitelist panel", interaction.response.send_message.await_args.args[0])

    async def test_noop_add_does_not_show_success_animation(self):
        import security_whitelist_ui
        panel = WhitelistPanel(guild_id=123, user_id=456)
        picker = WhitelistTargetPicker(panel, "add", "member")
        target = SimpleNamespace(id=987, display_name="Test Member")
        interaction = self.make_interaction()
        interaction.guild = SimpleNamespace(id=123, owner_id=1, get_member=lambda _id: target)
        interaction.response.send_message = AsyncMock()
        interaction.edit_original_response = AsyncMock()
        with patch.object(security_whitelist_ui, "staff_permission_allowed", AsyncMock(return_value=True)):
            with patch.object(security_whitelist_ui, "add_whitelist_entry", AsyncMock(return_value=False)):
                with patch.object(discord.ui.UserSelect, "values", new_callable=PropertyMock, return_value=[target]):
                    await picker.on_target_selected(interaction)
        embed = interaction.response.send_message.await_args.kwargs["embed"]
        self.assertEqual(embed.title, "CUTIE • Whitelist Unchanged")
        self.assertIn("Already whitelisted", embed.description)
        interaction.edit_original_response.assert_not_awaited()

    async def test_real_add_shows_success_animation(self):
        import security_whitelist_ui
        panel = WhitelistPanel(guild_id=123, user_id=456)
        picker = WhitelistTargetPicker(panel, "add", "member")
        target = SimpleNamespace(id=987, display_name="Test Member")
        picker.children[0].values = [target]
        interaction = self.make_interaction()
        interaction.guild = SimpleNamespace(id=123, owner_id=1, get_member=lambda _id: target)
        interaction.response.send_message = AsyncMock()
        interaction.edit_original_response = AsyncMock()
        with patch.object(security_whitelist_ui, "staff_permission_allowed", AsyncMock(return_value=True)):
            with patch.object(security_whitelist_ui, "add_whitelist_entry", AsyncMock(return_value=True)):
                with patch.object(security_whitelist_ui.asyncio, "sleep", AsyncMock()):
                    with patch.object(discord.ui.UserSelect, "values", new_callable=PropertyMock, return_value=[target]):
                        await picker.on_target_selected(interaction)
        embed = interaction.response.send_message.await_args.kwargs["embed"]
        self.assertEqual(embed.title, "CUTIE • Whitelist Success")
        self.assertEqual(interaction.edit_original_response.await_count, 3)

    async def test_view_entries_reports_database_failure_safely(self):
        import security_whitelist_ui
        panel = WhitelistPanel(guild_id=123, user_id=456)
        interaction = self.make_interaction()
        with patch.object(security_whitelist_ui, "list_whitelist_entries", AsyncMock(side_effect=RuntimeError("db down"))):
            await panel.view_entries.callback(interaction)
        interaction.response.send_message.assert_awaited_once()
        message = interaction.response.send_message.await_args.args[0]
        self.assertIn("couldn't be loaded", message)
        self.assertIn("no changes were made", message)

    async def test_view_entries_output_stays_under_discord_limit(self):
        import security_whitelist_ui
        panel = WhitelistPanel(guild_id=123, user_id=456)
        interaction = self.make_interaction()
        rows = [
            {"target_type": "member", "target_id": 10000000000000000 + i,
             "added_by": 20000000000000000 + i, "added_at": "2026-12-24 05:00:00"}
            for i in range(100)
        ]
        with patch.object(security_whitelist_ui, "list_whitelist_entries", AsyncMock(return_value=rows)):
            await panel.view_entries.callback(interaction)
        interaction.response.send_message.assert_awaited_once()
        message = interaction.response.send_message.await_args.args[0]
        self.assertLessEqual(len(message), 2000)
        self.assertIn("showing", message)


if __name__ == "__main__":
    unittest.main()
