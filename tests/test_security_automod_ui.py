import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from security_automod_ui import AutomodConfigPanel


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


if __name__ == "__main__":
    unittest.main()
