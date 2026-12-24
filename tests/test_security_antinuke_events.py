import unittest
import discord
import security_antinuke_events


class AntiNukeEventHandlerTests(unittest.TestCase):
    def test_member_remove_counts_only_verified_kick_audit(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        member = MagicMock()
        member.id = 123
        member.guild = MagicMock()

        async def scenario():
            with patch.object(security_antinuke_events, "_recent_audit_actor",
                              AsyncMock(return_value=(MagicMock(), MagicMock()))) as audit, \
                 patch.object(security_antinuke_events, "handle_detected_event",
                              AsyncMock()) as handle:
                await security_antinuke_events.on_member_remove(member)
                audit.assert_awaited_once_with(
                    member.guild, discord.AuditLogAction.kick, 123,
                    unittest.mock.ANY
                )
                handle.assert_awaited_once_with(member.guild, "member_kick", 123)

            with patch.object(security_antinuke_events, "_recent_audit_actor",
                              AsyncMock(return_value=(None, None))), \
                 patch.object(security_antinuke_events, "handle_detected_event",
                              AsyncMock()) as handle:
                await security_antinuke_events.on_member_remove(member)
                handle.assert_not_awaited()

        asyncio.run(scenario())

    def test_register_antinuke_listeners_includes_member_remove(self):
        from unittest.mock import MagicMock

        bot = MagicMock()
        security_antinuke_events.register_antinuke_listeners(bot)
        registered = {call.args[1] for call in bot.add_listener.call_args_list}
        self.assertIn("on_member_remove", registered)
        self.assertIn("on_member_ban", registered)

    def test_member_join_only_counts_bot_accounts(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        async def scenario():
            human = MagicMock()
            human.bot = False
            human.guild = MagicMock()
            human.id = 101
            bot_user = MagicMock()
            bot_user.bot = True
            bot_user.guild = MagicMock()
            bot_user.id = 202
            with patch.object(security_antinuke_events, "handle_detected_event",
                              AsyncMock()) as handle:
                await security_antinuke_events.on_member_join(human)
                handle.assert_not_awaited()
                await security_antinuke_events.on_member_join(bot_user)
                handle.assert_awaited_once_with(bot_user.guild, "bot_add", 202)

        asyncio.run(scenario())

    def test_register_antinuke_listeners_includes_bot_add_join(self):
        from unittest.mock import MagicMock

        bot = MagicMock()
        security_antinuke_events.register_antinuke_listeners(bot)
        registered = {call.args[1] for call in bot.add_listener.call_args_list}
        self.assertIn("on_member_join", registered)
        self.assertIn("on_member_remove", registered)

    def test_disabled_rule_never_reads_audit_or_records_event(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        guild = MagicMock()
        config = {"enabled": False}

        async def scenario():
            with patch.object(security_antinuke_events, "get_rule_config", AsyncMock(return_value=config)), \
                 patch.object(security_antinuke_events, "_recent_audit_actor", AsyncMock()) as audit, \
                 patch.object(security_antinuke_events, "record_event_and_check_threshold", AsyncMock()) as record:
                await security_antinuke_events.handle_detected_event(guild, "channel_delete", 123)
                audit.assert_not_awaited()
                record.assert_not_awaited()

        asyncio.run(scenario())

    def test_owner_and_bot_actor_are_never_counted(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        config = {"enabled": True}
        guild = MagicMock()
        guild.owner_id = 800
        guild.me.id = 900

        async def scenario(actor_id):
            actor = MagicMock(id=actor_id)
            entry = MagicMock()
            with patch.object(security_antinuke_events, "get_rule_config", AsyncMock(return_value=config)), \
                 patch.object(security_antinuke_events, "_recent_audit_actor", AsyncMock(return_value=(actor, entry))), \
                 patch.object(security_antinuke_events, "record_event_and_check_threshold", AsyncMock()) as record:
                await security_antinuke_events.handle_detected_event(guild, "channel_delete", 123)
                record.assert_not_awaited()

        asyncio.run(scenario(800))
        asyncio.run(scenario(900))

    def test_member_and_role_exemptions_skip_threshold_recording(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        config = {"enabled": True, "exempt_member_ids": [123],
                  "exempt_role_ids": [55]}
        guild = MagicMock()
        guild.owner_id = 800
        guild.me.id = 900
        actor = MagicMock(id=123)
        actor_member = MagicMock()
        actor_member.id = 123
        actor_member.roles = [MagicMock(id=55)]
        guild.get_member.return_value = actor_member

        async def scenario():
            with patch.object(security_antinuke_events, "get_rule_config", AsyncMock(return_value=config)), \
                 patch.object(security_antinuke_events, "_recent_audit_actor", AsyncMock(return_value=(actor, MagicMock()))), \
                 patch.object(security_antinuke_events, "record_event_and_check_threshold", AsyncMock()) as record:
                await security_antinuke_events.handle_detected_event(guild, "channel_delete", 123)
                record.assert_not_awaited()

        asyncio.run(scenario())

    def test_audit_actions_cover_configured_detection_rules(self):
        self.assertEqual(set(security_antinuke_events.AUDIT_ACTIONS),
                         set(__import__("security_antinuke").RULES))
        self.assertTrue(all(isinstance(action, discord.AuditLogAction)
                            for action in security_antinuke_events.AUDIT_ACTIONS.values()))

    def test_destructive_actions_are_manual_review_only(self):
        self.assertTrue({"kick", "tempban", "ban", "strip_roles"} <=
                        security_antinuke_events.HIGH_IMPACT_MANUAL)
        self.assertFalse({"warn", "kick", "tempban", "ban", "strip_roles"} &
                         security_antinuke_events.AUTO_ACTIONS)
        self.assertIn("warn", security_antinuke_events.MANUAL_REVIEW_ACTIONS)

    def test_ordinary_role_addition_is_not_dangerous(self):
        class Role:
            def __init__(self, role_id, **permissions):
                self.id = role_id
                self.permissions = type("Permissions", (), permissions)()

        class Member:
            def __init__(self, roles):
                self.roles = roles

        before = Member([Role(1)])
        after = Member([Role(1), Role(2, send_messages=True, view_channel=True)])
        self.assertFalse(security_antinuke_events.has_dangerous_added_role(before, after))

    def test_new_role_with_moderation_power_is_dangerous(self):
        class Role:
            def __init__(self, role_id, **permissions):
                self.id = role_id
                self.permissions = type("Permissions", (), permissions)()

        class Member:
            def __init__(self, roles):
                self.roles = roles

        before = Member([Role(1)])
        after = Member([Role(1), Role(2, ban_members=True)])
        self.assertTrue(security_antinuke_events.has_dangerous_added_role(before, after))

    def test_auto_actions_are_conservative(self):
        self.assertEqual(security_antinuke_events.AUTO_ACTIONS,
                         {"alert", "timeout"})
        self.assertIn("quarantine", security_antinuke_events.MANUAL_REVIEW_ACTIONS)
        self.assertNotIn("quarantine", security_antinuke_events.AUTO_ACTIONS)

    def test_unresolved_audit_actor_member_fails_closed(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        guild = MagicMock()
        guild.me = MagicMock(id=900)
        guild.owner_id = 800
        guild.get_member.return_value = None
        config = {
            "enabled": True, "exempt_member_ids": [], "exempt_role_ids": [],
            "threshold": 2, "window_seconds": 10, "punishments": ["alert", "timeout"],
            "timeout_seconds": 600, "alert_channel_id": None,
        }

        async def scenario():
            with patch.object(security_antinuke_events, "get_rule_config", AsyncMock(return_value=config)), \
                 patch.object(security_antinuke_events, "_recent_audit_actor",
                              AsyncMock(return_value=(MagicMock(id=123), MagicMock()))), \
                 patch.object(security_antinuke_events, "_send_alert", AsyncMock()) as alert, \
                 patch.object(security_antinuke_events, "record_event_and_check_threshold",
                              AsyncMock()) as record, \
                 patch.object(security_antinuke_events, "staff_permission_allowed",
                              AsyncMock()) as staff:
                await security_antinuke_events.handle_detected_event(
                    guild, "channel_delete", 456, 100.0
                )
                alert.assert_awaited_once()
                record.assert_not_awaited()
                staff.assert_not_awaited()

        asyncio.run(scenario())

    def test_timeout_is_not_attempted_without_moderate_members(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        guild = MagicMock()
        actor_member = MagicMock()
        actor_member.id = 123
        actor_member.roles = []
        actor_member.timeout = AsyncMock()
        guild.me = MagicMock(id=900)
        guild.me.guild_permissions.moderate_members = False
        guild.owner_id = 800
        guild.get_member.return_value = actor_member
        config = {
            "enabled": True, "exempt_member_ids": [], "exempt_role_ids": [],
            "threshold": 2, "window_seconds": 10, "punishments": ["alert", "timeout"],
            "timeout_seconds": 600, "alert_channel_id": None,
        }

        async def scenario():
            with patch.object(security_antinuke_events, "get_rule_config", AsyncMock(return_value=config)), \
                 patch.object(security_antinuke_events, "_recent_audit_actor",
                              AsyncMock(return_value=(MagicMock(id=123, mention="<@123>"), MagicMock()))), \
                 patch.object(security_antinuke_events, "_send_alert", AsyncMock()), \
                 patch.object(security_antinuke_events, "record_event_and_check_threshold",
                              AsyncMock(return_value=(True, 2, config))), \
                 patch.object(security_antinuke_events, "staff_permission_allowed",
                              AsyncMock(return_value=False)):
                await security_antinuke_events.handle_detected_event(
                    guild, "channel_delete", 456, 100.0
                )
                actor_member.timeout.assert_not_awaited()

        asyncio.run(scenario())


    def test_timeout_skips_target_at_or_above_bot_role(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        guild = MagicMock()
        actor_member = MagicMock()
        actor_member.id = 123
        actor_member.roles = []
        actor_member.top_role = 10
        actor_member.timeout = AsyncMock()
        guild.me = MagicMock(id=900)
        guild.me.guild_permissions.moderate_members = True
        guild.me.top_role = 10
        guild.owner_id = 800
        guild.get_member.return_value = actor_member
        config = {
            "enabled": True, "exempt_member_ids": [], "exempt_role_ids": [],
            "threshold": 2, "window_seconds": 10, "punishments": ["alert", "timeout"],
            "timeout_seconds": 600, "alert_channel_id": None,
        }

        async def scenario():
            with (
                patch.object(security_antinuke_events, "get_rule_config", AsyncMock(return_value=config)),
                patch.object(security_antinuke_events, "_recent_audit_actor",
                             AsyncMock(return_value=(MagicMock(id=123, mention="<@123>"), MagicMock()))),
                patch.object(security_antinuke_events, "_send_alert", AsyncMock()) as alert,
                patch.object(security_antinuke_events, "record_event_and_check_threshold",
                             AsyncMock(return_value=(True, 2, config))),
                patch.object(security_antinuke_events, "staff_permission_allowed",
                             AsyncMock(return_value=False)),
            ):
                await security_antinuke_events.handle_detected_event(
                    guild, "channel_delete", 456, 100.0
                )
                actor_member.timeout.assert_not_awaited()
                alert.assert_awaited()

        asyncio.run(scenario())

    def test_timeout_skips_server_owner(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        guild = MagicMock()
        actor_member = MagicMock()
        actor_member.id = 800
        actor_member.roles = []
        actor_member.timeout = AsyncMock()
        guild.me = MagicMock(id=900)
        guild.me.guild_permissions.moderate_members = True
        guild.me.top_role = 20
        guild.owner_id = 800
        guild.get_member.return_value = actor_member
        config = {
            "enabled": True, "exempt_member_ids": [], "exempt_role_ids": [],
            "threshold": 2, "window_seconds": 10, "punishments": ["alert", "timeout"],
            "timeout_seconds": 600, "alert_channel_id": None,
        }

        async def scenario():
            with patch.object(security_antinuke_events, "get_rule_config", AsyncMock(return_value=config)), \
                 patch.object(security_antinuke_events, "_recent_audit_actor",
                              AsyncMock(return_value=(MagicMock(id=800, mention="<@800>"), MagicMock()))), \
                 patch.object(security_antinuke_events, "_send_alert", AsyncMock()) as alert, \
                 patch.object(security_antinuke_events, "record_event_and_check_threshold",
                              AsyncMock(return_value=(True, 2, config))), \
                 patch.object(security_antinuke_events, "staff_permission_allowed",
                              AsyncMock(return_value=False)):
                await security_antinuke_events.handle_detected_event(
                    guild, "channel_delete", 456, 100.0
                )
                actor_member.timeout.assert_not_awaited()
                # Owner events are exempt entirely; no alert, counter or punishment.
                alert.assert_not_awaited()

        asyncio.run(scenario())


    def test_webhook_audit_match_accepts_affected_channel_in_extra(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        guild = MagicMock()
        entry = MagicMock()
        entry.created_at = datetime.fromtimestamp(100.0, tz=timezone.utc)
        entry.target.id = 7777  # webhook ID, not the gateway channel ID
        entry.extra.channel.id = 123
        entry.user = MagicMock(id=456)

        async def audit_logs(**kwargs):
            yield entry

        guild.audit_logs = audit_logs
        actor, matched = asyncio.run(security_antinuke_events._recent_audit_actor(
            guild, discord.AuditLogAction.webhook_create, 123, 100.0
        ))
        self.assertIsNotNone(actor)
        self.assertIs(matched, entry)

    def test_webhook_audit_match_rejects_wrong_channel(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        guild = MagicMock()
        entry = MagicMock()
        entry.created_at = datetime.fromtimestamp(100.0, tz=timezone.utc)
        entry.target.id = 7777
        entry.extra.channel.id = 999
        entry.user = MagicMock(id=456)

        async def audit_logs(**kwargs):
            yield entry

        guild.audit_logs = audit_logs
        actor, matched = asyncio.run(security_antinuke_events._recent_audit_actor(
            guild, discord.AuditLogAction.webhook_create, 123, 100.0
        ))
        self.assertIsNone(actor)
        self.assertIsNone(matched)


    def test_guild_update_audit_target_is_not_assumed_to_be_guild_id(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        guild = MagicMock()
        entry = MagicMock()
        entry.created_at = datetime.fromtimestamp(100.0, tz=timezone.utc)
        entry.target.id = 123  # even if IDs happen to line up, actor is ambiguous
        entry.user = MagicMock(id=456)

        async def audit_logs(**kwargs):
            yield entry

        guild.audit_logs = audit_logs
        actor, matched = asyncio.run(security_antinuke_events._recent_audit_actor(
            guild, discord.AuditLogAction.guild_update, 123, 100.0
        ))
        self.assertIsNone(actor)
        self.assertIsNone(matched)

    def test_audit_actor_match_rejects_stale_and_future_entries(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        async def scenario(entry_timestamp):
            guild = MagicMock()
            entry = MagicMock()
            entry.created_at = datetime.fromtimestamp(entry_timestamp, tz=timezone.utc)
            entry.target.id = 123
            entry.user = MagicMock(id=456)

            async def audit_logs(**kwargs):
                yield entry

            guild.audit_logs = audit_logs
            return await security_antinuke_events._recent_audit_actor(
                guild, discord.AuditLogAction.channel_delete, 123, 100.0
            )

        # Audit API latency may put an entry a few seconds after gateway event.
        actor, entry = asyncio.run(scenario(104.0))
        self.assertIsNotNone(actor)
        self.assertIsNotNone(entry)
        # Old or arbitrarily newer entries must not be attributed to the event.
        for timestamp in (91.0, 106.0, 130.0):
            with self.subTest(timestamp=timestamp):
                actor, entry = asyncio.run(scenario(timestamp))
                self.assertIsNone(actor)
                self.assertIsNone(entry)

    def test_audit_actor_match_rejects_wrong_target(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        guild = MagicMock()
        entry = MagicMock()
        entry.created_at = datetime.fromtimestamp(100.0, tz=timezone.utc)
        entry.target.id = 999
        entry.user = MagicMock(id=456)

        async def audit_logs(**kwargs):
            yield entry

        guild.audit_logs = audit_logs
        actor, matched = asyncio.run(security_antinuke_events._recent_audit_actor(
            guild, discord.AuditLogAction.channel_delete, 123, 100.0
        ))
        self.assertIsNone(actor)
        self.assertIsNone(matched)


    def test_webhook_gateway_update_does_not_count_ambiguous_create(self):
        import asyncio
        from unittest.mock import AsyncMock, patch, MagicMock

        channel = MagicMock()
        channel.guild.id = 1
        config = {"enabled": True}

        async def scenario():
            with patch.object(security_antinuke_events, "get_rule_config", AsyncMock(return_value=config)), \
                 patch.object(security_antinuke_events, "_send_alert", AsyncMock()) as alert, \
                 patch.object(security_antinuke_events, "handle_detected_event", AsyncMock()) as handle:
                await security_antinuke_events.on_webhooks_update(channel)
                alert.assert_awaited_once()
                handle.assert_not_awaited()

        asyncio.run(scenario())


    def test_security_cog_setup_initializes_db_and_registers_antinuke_listeners(self):
        import asyncio
        from unittest.mock import AsyncMock, MagicMock, patch
        import security

        bot = MagicMock()

        async def scenario():
            with patch.object(security, "init_db", AsyncMock()) as init_db, \
                 patch("security_antinuke_events.register_antinuke_listeners") as register:
                await security.setup(bot)
                init_db.assert_awaited_once()
                register.assert_called_once_with(bot)

        asyncio.run(scenario())


    def test_audit_timestamp_boundary_is_inclusive_but_outside_window_rejected(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        async def scenario(timestamp):
            guild = MagicMock()
            entry = MagicMock()
            entry.created_at = datetime.fromtimestamp(timestamp, tz=timezone.utc)
            entry.target.id = 123
            entry.user = MagicMock(id=456)

            async def audit_logs(**kwargs):
                yield entry

            guild.audit_logs = audit_logs
            return await security_antinuke_events._recent_audit_actor(
                guild, discord.AuditLogAction.channel_delete, 123, 100.0
            )

        # The documented correlation tolerance is [-8s, +5s], inclusive.
        for timestamp in (92.0, 105.0):
            with self.subTest(timestamp=timestamp):
                actor, entry = asyncio.run(scenario(timestamp))
                self.assertIsNotNone(actor)
                self.assertIsNotNone(entry)
        for timestamp in (91.999, 105.001):
            with self.subTest(timestamp=timestamp):
                actor, entry = asyncio.run(scenario(timestamp))
                self.assertIsNone(actor)
                self.assertIsNone(entry)

    def test_audit_entry_without_user_is_ignored(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        guild = MagicMock()
        entry = MagicMock()
        entry.created_at = datetime.fromtimestamp(100.0, tz=timezone.utc)
        entry.target.id = 123
        entry.user = None

        async def audit_logs(**kwargs):
            yield entry

        guild.audit_logs = audit_logs
        actor, matched = asyncio.run(security_antinuke_events._recent_audit_actor(
            guild, discord.AuditLogAction.channel_delete, 123, 100.0
        ))
        self.assertIsNone(actor)
        self.assertIsNone(matched)

    def test_unexpected_audit_lookup_error_fails_closed(self):
        import asyncio
        from unittest.mock import MagicMock

        guild = MagicMock()

        async def audit_logs(**kwargs):
            raise RuntimeError("unexpected audit iterator failure")
            yield  # make this an async generator

        guild.audit_logs = audit_logs
        actor, matched = asyncio.run(
            security_antinuke_events._recent_audit_actor(
                guild, discord.AuditLogAction.channel_delete, 123, 100.0
            )
        )
        self.assertIsNone(actor)
        self.assertIsNone(matched)

    def test_audit_log_permission_or_http_failure_fails_closed(self):
        import asyncio
        from unittest.mock import MagicMock

        for error in (discord.Forbidden(MagicMock(), "no audit permission"),
                      discord.HTTPException(MagicMock(), "audit API unavailable")):
            with self.subTest(error=type(error).__name__):
                guild = MagicMock()

                async def audit_logs(**kwargs):
                    raise error
                    yield  # make this an async generator

                guild.audit_logs = audit_logs
                actor, matched = asyncio.run(
                    security_antinuke_events._recent_audit_actor(
                        guild, discord.AuditLogAction.channel_delete, 123, 100.0
                    )
                )
                self.assertIsNone(actor)
                self.assertIsNone(matched)

    def test_guild_update_audit_actor_is_never_inferred_from_ambiguous_target(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        guild = MagicMock()
        entry = MagicMock()
        entry.created_at = datetime.fromtimestamp(100.0, tz=timezone.utc)
        entry.target.id = 1
        entry.user = MagicMock(id=456)

        async def audit_logs(**kwargs):
            yield entry

        guild.audit_logs = audit_logs
        actor, matched = asyncio.run(security_antinuke_events._recent_audit_actor(
            guild, discord.AuditLogAction.guild_update, 1, 100.0
        ))
        self.assertIsNone(actor)
        self.assertIsNone(matched)

    def test_webhook_audit_extra_channel_must_match_exact_target(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        async def scenario(channel_id):
            guild = MagicMock()
            entry = MagicMock()
            entry.created_at = datetime.fromtimestamp(100.0, tz=timezone.utc)
            entry.target.id = 999
            entry.extra.channel.id = channel_id
            entry.user = MagicMock(id=456)

            async def audit_logs(**kwargs):
                yield entry

            guild.audit_logs = audit_logs
            return await security_antinuke_events._recent_audit_actor(
                guild, discord.AuditLogAction.webhook_create, 123, 100.0
            )

        actor, entry = asyncio.run(scenario(123))
        self.assertIsNotNone(actor)
        self.assertIsNotNone(entry)
        actor, entry = asyncio.run(scenario(124))
        self.assertIsNone(actor)
        self.assertIsNone(entry)


if __name__ == "__main__":
    unittest.main()
