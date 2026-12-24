import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
import security


class SecurityLiveOverviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_dashboard_uses_saved_rule_states_and_reports_missing_log_channel(self):
        guild = SimpleNamespace(id=123, get_channel=lambda _channel_id: None)
        settings = {"log_channel_id": 987, "auto_setup_completed": 1}
        automod_rules = {"spam": "Spam", "everyone_here": "Broadcast tags"}
        antinuke_rules = {"channel_delete": "Channel deletion", "role_delete": "Role deletion"}
        automod_configs = {
            "spam": {"enabled": True},
            "everyone_here": {"enabled": False},
        }
        antinuke_configs = {
            "channel_delete": {"enabled": True},
            "role_delete": {"enabled": False},
        }

        with patch.object(security, "get_security_settings", new=AsyncMock(return_value=settings)), \
             patch("security_automod.RULES", automod_rules), \
             patch("security_automod.get_all_automod_configs", new=AsyncMock(return_value=automod_configs)), \
             patch("security_antinuke.RULES", antinuke_rules), \
             patch("security_antinuke.get_rule_config", new=AsyncMock(side_effect=lambda _guild, key: antinuke_configs[key])), \
             patch("security_moderation.list_cases", new=AsyncMock(return_value=[{"case_id": 1}])):
            embed = await security.build_security_live_overview(guild)

        self.assertIsInstance(embed, discord.Embed)
        fields = {field.name: field.value for field in embed.fields}
        self.assertIn("1/2 ON", fields["🧹 Automod"])
        self.assertIn("1/2 ON", fields["🌋 AntiNuke"])
        self.assertEqual(fields["📣 Everyone / Here"], "**OFF**")
        self.assertIn("Not configured / channel missing", fields["📁 Security Logs"])
        self.assertIn("Complete", fields["📁 Security Logs"])
        self.assertIn("1 latest case", fields["🔨 Moderation"])\n        self.assertIn("not the all-time total", fields["🔨 Moderation"])
        self.assertIn("configuration-based", embed.footer.text.lower())


if __name__ == "__main__":
    unittest.main()
