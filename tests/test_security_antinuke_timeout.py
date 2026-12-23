"""Regression tests for guarded AntiNuke timeout execution."""
import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import security_antinuke_events as events


def make_scenario(actor_id=123, bot_id=900, owner_id=800, authorized=False,
                  moderate_members=True, bot_top_role=20, actor_top_role=10):
    guild = MagicMock()
    guild.owner_id = owner_id
    guild.me = MagicMock()
    guild.me.id = bot_id
    guild.me.guild_permissions.moderate_members = moderate_members
    guild.me.top_role = bot_top_role
    actor_member = MagicMock()
    actor_member.id = actor_id
    actor_member.roles = []
    actor_member.top_role = actor_top_role
    actor_member.timeout = AsyncMock()
    guild.get_member.return_value = actor_member
    actor = MagicMock()
    actor.id = actor_id
    actor.mention = f"<@{actor_id}>"
    config = {
        "enabled": True, "exempt_member_ids": [], "exempt_role_ids": [],
        "threshold": 2, "window_seconds": 10,
        "punishments": ["alert", "timeout"], "timeout_seconds": 600,
        "alert_channel_id": None,
    }
    return guild, actor_member, actor, config


class AntiNukeTimeoutSafetyTests(unittest.TestCase):
    def run_handler(self, guild, actor, config, authorized=False):
        async def scenario():
            with patch.object(events, "get_rule_config", AsyncMock(return_value=config)), \
                 patch.object(events, "_recent_audit_actor", AsyncMock(return_value=(actor, MagicMock()))), \
                 patch.object(events, "_send_alert", AsyncMock()) as alert, \
                 patch.object(events, "record_event_and_check_threshold",
                              AsyncMock(return_value=(True, 2, config))), \
                 patch.object(events, "staff_permission_allowed",
                              AsyncMock(return_value=authorized)):
                await events.handle_detected_event(guild, "channel_delete", 456, 100.0)
                return alert
        return asyncio.run(scenario())

    def test_bot_member_is_never_timed_out(self):
        guild, target, actor, config = make_scenario(actor_id=900, bot_id=900)
        self.run_handler(guild, actor, config)
        target.timeout.assert_not_awaited()

    def test_authorized_staff_event_only_alerts_no_timeout(self):
        guild, target, actor, config = make_scenario(authorized=True)
        self.run_handler(guild, actor, config, authorized=True)
        target.timeout.assert_not_awaited()

    def test_equal_or_higher_target_role_is_not_timed_out(self):
        guild, target, actor, config = make_scenario(bot_top_role=10, actor_top_role=10)
        self.run_handler(guild, actor, config)
        target.timeout.assert_not_awaited()

    def test_timeout_forbidden_or_http_error_does_not_crash_handler(self):
        for error in (
            discord.Forbidden(MagicMock(), "missing permission"),
            discord.HTTPException(MagicMock(), "API failure"),
        ):
            with self.subTest(error=type(error).__name__):
                guild, target, actor, config = make_scenario()
                target.timeout.side_effect = error
                self.run_handler(guild, actor, config)
                target.timeout.assert_awaited_once()

    def test_timeout_duration_is_bounded_and_uses_reason(self):
        guild, target, actor, config = make_scenario()
        config["timeout_seconds"] = 99999999
        self.run_handler(guild, actor, config)
        target.timeout.assert_awaited_once()
        until, = target.timeout.call_args.args
        reason = target.timeout.call_args.kwargs["reason"]
        self.assertGreater(until, discord.utils.utcnow())
        self.assertIn("channel_delete", reason)

    def test_server_owner_is_never_timed_out(self):
        guild, target, actor, config = make_scenario(actor_id=800, owner_id=800)
        self.run_handler(guild, actor, config)
        target.timeout.assert_not_awaited()

    def test_missing_moderate_members_permission_skips_timeout(self):
        guild, target, actor, config = make_scenario(moderate_members=False)
        self.run_handler(guild, actor, config)
        target.timeout.assert_not_awaited()

    def test_target_role_above_bot_role_skips_timeout(self):
        guild, target, actor, config = make_scenario(bot_top_role=10, actor_top_role=11)
        self.run_handler(guild, actor, config)
        target.timeout.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
