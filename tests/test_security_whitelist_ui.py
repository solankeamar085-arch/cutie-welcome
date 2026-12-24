import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from security_whitelist_ui import WhitelistPanel, WhitelistTargetModal


class WhitelistModalGuardTests(unittest.IsolatedAsyncioTestCase):
    def make_interaction(self, user_id=456, guild_id=123):
        return SimpleNamespace(
            guild_id=guild_id,
            guild=SimpleNamespace(id=guild_id, owner_id=1),
            user=SimpleNamespace(id=user_id, roles=[]),
            response=SimpleNamespace(send_message=AsyncMock(), is_done=lambda: False),
        )

    async def test_modal_snapshots_selected_category(self):
        panel = WhitelistPanel(guild_id=123, user_id=456)
        panel.category = "automod"
        modal = WhitelistTargetModal(panel, "add")
        panel.category = "antinuke"
        self.assertEqual(modal.category, "automod")

    async def test_modal_rejects_wrong_guild(self):
        panel = WhitelistPanel(guild_id=123, user_id=456)
        modal = WhitelistTargetModal(panel, "add")
        interaction = self.make_interaction(guild_id=999)
        await modal.on_submit(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("another server", interaction.response.send_message.await_args.args[0])

    async def test_modal_rejects_non_opener(self):
        panel = WhitelistPanel(guild_id=123, user_id=456)
        modal = WhitelistTargetModal(panel, "add")
        interaction = self.make_interaction(user_id=789)
        await modal.on_submit(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertIn("opened this whitelist panel", interaction.response.send_message.await_args.args[0])

    async def test_remove_modal_uses_its_category_snapshot(self):
        import security_whitelist_ui

        panel = WhitelistPanel(guild_id=123, user_id=456)
        panel.category = "automod"
        modal = WhitelistTargetModal(panel, "remove")
        panel.category = "antinuke"
        modal.target_id = SimpleNamespace(value="12345678901234567")
        member = SimpleNamespace(id=12345678901234567)
        guild = SimpleNamespace(
            id=123, owner_id=1, get_role=lambda _id: None,
            fetch_member=AsyncMock(return_value=member),
        )
        interaction = SimpleNamespace(
            guild_id=123, guild=guild, user=SimpleNamespace(id=456, roles=[]),
            response=SimpleNamespace(send_message=AsyncMock()),
        )
        with patch.object(security_whitelist_ui, "staff_permission_allowed", AsyncMock(return_value=True)):
            with patch("security_whitelist_ui.remove_whitelist_entry", AsyncMock(return_value=True)) as remove:
                await modal.on_submit(interaction)
        remove.assert_awaited_once_with(123, "automod", "member", 12345678901234567, 456)

    async def test_view_entries_reports_database_failure_safely(self):
        import security_whitelist_ui

        panel = WhitelistPanel(guild_id=123, user_id=456)
        interaction = self.make_interaction()
        with patch.object(security_whitelist_ui, "list_whitelist_entries", AsyncMock(side_effect=RuntimeError("db down"))):
            await panel.view_entries.callback(interaction, SimpleNamespace())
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
            await panel.view_entries.callback(interaction, SimpleNamespace())
        interaction.response.send_message.assert_awaited_once()
        message = interaction.response.send_message.await_args.args[0]
        self.assertLessEqual(len(message), 2000)
        self.assertIn("showing", message)


if __name__ == "__main__":
    unittest.main()
