import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from security_whitelist_ui import WhitelistPanel, WhitelistTargetModal


class WhitelistModalGuardTests(unittest.IsolatedAsyncioTestCase):
    def make_interaction(self, user_id=456, guild_id=123):
        return SimpleNamespace(
            guild_id=guild_id,
            guild=SimpleNamespace(id=guild_id, owner_id=1),
            user=SimpleNamespace(id=user_id, roles=[]),
            response=SimpleNamespace(send_message=AsyncMock()),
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


if __name__ == "__main__":
    unittest.main()
