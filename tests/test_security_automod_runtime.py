import unittest
from types import SimpleNamespace

from security_automod_runtime import detect_rule, _windows, _record_message, MAX_TRACKED_KEYS
import asyncio
from unittest.mock import AsyncMock

from security_automod_runtime import _execute_actions
from security_automod import validate_config, default_config


class AutomodDetectorTests(unittest.TestCase):
    def setUp(self):
        self.key = (123, 456)
        _windows.pop(self.key, None)
        self.cfg = {
            "threshold": 5, "window_seconds": 10, "max_mentions": 3,
            "max_caps_percent": 80, "words": ["badword"],
            "allowed_domains": ["trusted.example"],
        }

    def message(self, mentions=0, role_mentions=0, attachments=None):
        return SimpleNamespace(
            mentions=[None] * mentions,
            role_mentions=[None] * role_mentions,
            mention_everyone=False,
            attachments=attachments or [],
        )

    def test_tracking_history_is_bounded(self):
        _windows.clear()
        for i in range(MAX_TRACKED_KEYS):
            _record_message((1, i), i, "hello")
        _record_message((1, MAX_TRACKED_KEYS + 1), MAX_TRACKED_KEYS, "new")
        self.assertLessEqual(len(_windows), MAX_TRACKED_KEYS)
        self.assertIn((1, MAX_TRACKED_KEYS + 1), _windows)

    def test_mentions_threshold(self):
        self.assertFalse(detect_rule("mentions", self.message(2), "", self.cfg, 1, self.key))
        self.assertTrue(detect_rule("mentions", self.message(3), "", self.cfg, 1, self.key))

    def test_everyone_here_broadcast_is_counted_as_a_mention(self):
        message = self.message(mentions=2)
        message.mention_everyone = True  # Discord uses this for @everyone and @here
        self.assertTrue(detect_rule("mentions", message, "", self.cfg, 1, self.key))

    def test_broadcast_mention_alone_respects_configured_threshold(self):
        message = self.message()
        message.mention_everyone = True
        self.cfg["max_mentions"] = 1
        self.assertTrue(detect_rule("mentions", message, "", self.cfg, 1, self.key))

    def test_word_filter_case_insensitive(self):
        self.assertTrue(detect_rule("bad_words", self.message(), "A BADWORD!", self.cfg, 1, self.key))
        self.assertFalse(detect_rule("bad_words", self.message(), "safe text", self.cfg, 1, self.key))

    def test_word_filter_avoids_partial_word_false_positive(self):
        self.cfg["words"] = ["ass"]
        self.assertFalse(detect_rule("bad_words", self.message(), "class assignment", self.cfg, 1, self.key))
        self.assertTrue(detect_rule("bad_words", self.message(), "That is an ass!", self.cfg, 1, self.key))

    def test_word_filter_supports_phrases(self):
        self.cfg["words"] = ["bad word"]
        self.assertTrue(detect_rule("bad_words", self.message(), "BAD   WORD!", self.cfg, 1, self.key))
        self.assertFalse(detect_rule("bad_words", self.message(), "badword", self.cfg, 1, self.key))

    def test_caps_uses_configured_percent(self):
        self.assertTrue(detect_rule("caps", self.message(), "THIS IS ALL CAPS", self.cfg, 1, self.key))
        self.assertFalse(detect_rule("caps", self.message(), "This is mixed Case", self.cfg, 1, self.key))

    def test_malformed_url_is_not_trusted_by_domain_allowlist(self):
        self.assertTrue(detect_rule("links", self.message(), "https://[malformed", self.cfg, 1, self.key))

    def test_allowed_domain_matches_hostname_not_url_substring(self):
        self.assertFalse(detect_rule("links", self.message(), "https://trusted.example/path", self.cfg, 1, self.key))
        self.assertTrue(detect_rule("links", self.message(), "https://trusted.example.evil.test/path", self.cfg, 1, self.key))
        self.assertTrue(detect_rule("links", self.message(), "https://evil.test", self.cfg, 1, self.key))


    def test_allowed_subdomain_is_trusted_but_untrusted_link_in_same_message_matches(self):
        self.assertFalse(detect_rule("links", self.message(), "https://docs.trusted.example/page", self.cfg, 1, self.key))
        self.assertTrue(detect_rule("links", self.message(), "https://docs.trusted.example/page https://evil.test", self.cfg, 1, self.key))

    def test_allowed_domain_does_not_trust_lookalike_hostname(self):
        self.assertTrue(detect_rule("links", self.message(), "https://trusted-example/path", self.cfg, 1, self.key))

    def test_invite_and_attachment_detection(self):
        self.assertTrue(detect_rule("invite_links", self.message(), "Join discord.gg/abcdef", self.cfg, 1, self.key))
        self.assertTrue(detect_rule("attachments", self.message(attachments=[object()]), "", self.cfg, 1, self.key))
        self.assertFalse(detect_rule("attachments", self.message(), "", self.cfg, 1, self.key))

    def test_spam_does_not_flag_distinct_messages(self):
        _windows[self.key].extend([(1, "one"), (2, "two"), (3, "three"), (4, "four"), (5, "five")])
        self.assertFalse(detect_rule("spam", self.message(), "five", self.cfg, 5, self.key))

    def test_spam_does_not_flag_below_threshold(self):
        _windows[self.key].extend([(1, "same"), (2, "same"), (3, "same"), (4, "same")])
        self.assertFalse(detect_rule("spam", self.message(), "same", self.cfg, 4, self.key))

    def test_spam_requires_repeated_messages_in_window(self):
        _windows[self.key].extend([(1, "same"), (2, "same"), (3, "same"), (4, "same"), (5, "same")])
        self.assertTrue(detect_rule("spam", self.message(), "same", self.cfg, 5, self.key))
        self.assertFalse(detect_rule("spam", self.message(), "different", self.cfg, 20, self.key))


class AutomodActionConfigTests(unittest.TestCase):
    def test_only_runtime_supported_automod_actions_are_accepted(self):
        from security_automod import DEFAULT, validate_config
        for action in ("alert", "delete_message", "timeout"):
            config = validate_config("spam", {**DEFAULT, "punishments": [action]})
            self.assertEqual(config["punishments"], [action])
        for unsupported in ("warn", "kick", "ban", "tempban", "strip_roles", "quarantine"):
            with self.subTest(action=unsupported):
                with self.assertRaises(ValueError):
                    validate_config("spam", {**DEFAULT, "punishments": [unsupported]})


class AutomodActionSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_delete_action_skips_when_bot_lacks_manage_messages(self):
        member = SimpleNamespace(id=42, top_role=1)
        guild = SimpleNamespace(id=7, owner=SimpleNamespace(id=1), me=SimpleNamespace(guild_permissions=SimpleNamespace(manage_messages=False)))
        guild.me.guild_permissions.moderate_members = False
        message = SimpleNamespace(guild=guild, author=member, delete=AsyncMock())
        await _execute_actions(message, "spam", {"punishments": ["delete_message"], "timeout_seconds": 300})
        message.delete.assert_not_awaited()

    async def test_unknown_action_is_not_executed(self):
        member = SimpleNamespace(id=42, top_role=1)
        guild = SimpleNamespace(id=7, owner=SimpleNamespace(id=1), me=SimpleNamespace(guild_permissions=SimpleNamespace(manage_messages=True, moderate_members=True)))
        message = SimpleNamespace(guild=guild, author=member, delete=AsyncMock())
        await _execute_actions(message, "spam", {"punishments": ["ban"], "timeout_seconds": 300})
        message.delete.assert_not_awaited()

    async def test_timeout_skips_member_at_or_above_bot_hierarchy(self):
        member = SimpleNamespace(id=42, top_role=10, timeout=AsyncMock())
        bot_member = SimpleNamespace(id=99, top_role=10, guild_permissions=SimpleNamespace(moderate_members=True))
        guild = SimpleNamespace(id=7, owner=SimpleNamespace(id=1), me=bot_member)
        message = SimpleNamespace(guild=guild, author=member)
        await _execute_actions(message, "spam", {"punishments": ["timeout"], "timeout_seconds": 300})
        member.timeout.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()


class AutomodConfigFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_config_database_failure_does_not_record_spam_history(self):
        from unittest.mock import patch
        import security_automod_runtime as runtime
        guild = SimpleNamespace(id=700, me=None)
        author = SimpleNamespace(id=701, bot=False, roles=[])
        message = SimpleNamespace(guild=guild, author=author, content="repeated message")
        with patch.object(runtime, "is_whitelisted", new=AsyncMock(return_value=False)), \
             patch.object(runtime, "get_all_automod_configs", new=AsyncMock(side_effect=OSError("database unavailable"))), \
             patch.object(runtime, "_record_message") as record:
            await runtime.handle_message(message)
        record.assert_not_called()


class AutomodAlertLoggingTests(unittest.IsolatedAsyncioTestCase):
    async def test_alert_without_configured_log_channel_is_safe(self):
        from unittest.mock import patch
        member = SimpleNamespace(id=42, top_role=1)
        guild = SimpleNamespace(id=7, owner=SimpleNamespace(id=1), me=SimpleNamespace(guild_permissions=SimpleNamespace(manage_messages=True, moderate_members=True)), get_channel=lambda _id: None)
        message = SimpleNamespace(guild=guild, author=member, channel=SimpleNamespace(name="general"), delete=AsyncMock())
        with patch("security.get_security_settings", new=AsyncMock(return_value={"log_channel_id": None})):
            await _execute_actions(message, "spam", {"punishments": ["alert", "delete_message"], "timeout_seconds": 300})
        message.delete.assert_awaited_once()

    async def test_forbidden_alert_does_not_abort_later_action(self):
        from unittest.mock import MagicMock, patch
        import discord
        channel = MagicMock(spec=discord.TextChannel)
        channel.send = AsyncMock(side_effect=discord.Forbidden(MagicMock(), "no permission"))
        member = SimpleNamespace(id=42, top_role=1)
        guild = SimpleNamespace(id=7, owner=SimpleNamespace(id=1), me=SimpleNamespace(guild_permissions=SimpleNamespace(manage_messages=True, moderate_members=True)), get_channel=lambda _id: channel)
        message = SimpleNamespace(guild=guild, author=member, channel=SimpleNamespace(name="general"), delete=AsyncMock())
        with patch("security.get_security_settings", new=AsyncMock(return_value={"log_channel_id": 99})):
            await _execute_actions(message, "spam", {"punishments": ["alert", "delete_message"], "timeout_seconds": 300})
        channel.send.assert_awaited_once()
        message.delete.assert_awaited_once()

class AutomodRulePriorityTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_first_matching_enabled_rule_executes_actions(self):
        from unittest.mock import patch
        import security_automod_runtime as runtime

        guild = SimpleNamespace(id=800)
        author = SimpleNamespace(id=801, bot=False, roles=[])
        message = SimpleNamespace(guild=guild, author=author, content="matches several rules")
        configs = {
            rule: {"enabled": True, "punishments": ["alert"], "timeout_seconds": 300}
            for rule in runtime.RULES
        }
        matches = []

        def fake_detect(rule, *_args):
            matches.append(rule)
            return rule in ("spam", "mentions")

        with patch.object(runtime, "is_whitelisted", new=AsyncMock(return_value=False)), \
             patch.object(runtime, "get_all_automod_configs", new=AsyncMock(return_value=configs)), \
             patch.object(runtime, "_record_message"), \
             patch.object(runtime, "detect_rule", side_effect=fake_detect), \
             patch.object(runtime, "_execute_actions", new=AsyncMock()) as execute:
            await runtime.handle_message(message)

        self.assertEqual(matches, ["spam"])
        execute.assert_awaited_once_with(message, "spam", configs["spam"])



class AutomodConfiguredAlertChannelTests(unittest.IsolatedAsyncioTestCase):
    async def test_alert_prefers_rule_configured_channel_over_security_log(self):
        from unittest.mock import MagicMock, patch
        import discord
        configured = MagicMock(spec=discord.TextChannel)
        fallback = MagicMock(spec=discord.TextChannel)
        guild = SimpleNamespace(
            id=7,
            owner=SimpleNamespace(id=1),
            me=SimpleNamespace(guild_permissions=SimpleNamespace(manage_messages=True, moderate_members=True)),
            get_channel=lambda channel_id: {88: configured, 99: fallback}.get(channel_id),
        )
        member = SimpleNamespace(id=42, top_role=1)
        message = SimpleNamespace(guild=guild, author=member, channel=SimpleNamespace(name="general"), delete=AsyncMock())
        with patch("security.get_security_settings", new=AsyncMock(return_value={"log_channel_id": 99})):
            await _execute_actions(message, "spam", {
                "punishments": ["alert"], "timeout_seconds": 300, "alert_channel_id": 88,
            })
        configured.send.assert_awaited_once()
        fallback.send.assert_not_awaited()


class RuleSpecificWhitelistRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_matching_rule_checks_its_category_whitelist_before_actions(self):
        import security_automod_runtime as runtime
        from unittest.mock import patch
        guild = SimpleNamespace(id=901)
        author = SimpleNamespace(id=902, bot=False, roles=[])
        message = SimpleNamespace(guild=guild, author=author, content="@everyone")
        configs = {rule: {"enabled": rule == "everyone_here", "punishments": ["timeout"], "timeout_seconds": 300}
                   for rule in runtime.RULES}
        async def whitelist(guild_id, category, member_id, role_ids):
            return category == "everyone_here"
        with patch.object(runtime, "is_whitelisted", new=AsyncMock(side_effect=whitelist)), \
             patch.object(runtime, "get_all_automod_configs", new=AsyncMock(return_value=configs)), \
             patch.object(runtime, "_record_message"), \
             patch.object(runtime, "detect_rule", return_value=True), \
             patch.object(runtime, "_execute_actions", new=AsyncMock()) as execute:
            await runtime.handle_message(message)
        execute.assert_not_awaited()

    async def test_rule_whitelist_database_error_skips_punishment(self):
        import security_automod_runtime as runtime
        from unittest.mock import patch
        guild = SimpleNamespace(id=903)
        author = SimpleNamespace(id=904, bot=False, roles=[])
        message = SimpleNamespace(guild=guild, author=author, content="test")
        configs = {rule: {"enabled": rule == "spam", "punishments": ["timeout"], "timeout_seconds": 300}
                   for rule in runtime.RULES}
        with patch.object(runtime, "is_whitelisted", new=AsyncMock(side_effect=[False, OSError("db unavailable")])), \
             patch.object(runtime, "get_all_automod_configs", new=AsyncMock(return_value=configs)), \
             patch.object(runtime, "_record_message"), \
             patch.object(runtime, "detect_rule", return_value=True), \
             patch.object(runtime, "_execute_actions", new=AsyncMock()) as execute:
            await runtime.handle_message(message)
        execute.assert_not_awaited()


class EveryoneHereRuleTests(unittest.TestCase):
    def test_rule_detects_discord_broadcast_mention(self):
        message = SimpleNamespace(mention_everyone=True)
        cfg = {"max_mentions": 5}
        self.assertTrue(detect_rule("everyone_here", message, "@everyone important announcement", cfg, 1, (1, 2)))
        self.assertTrue(detect_rule("everyone_here", message, "@here update", cfg, 1, (1, 2)))

    def test_rule_does_not_trigger_without_broadcast_mention(self):
        message = SimpleNamespace(mention_everyone=False)
        cfg = {"max_mentions": 5}
        self.assertFalse(detect_rule("everyone_here", message, "hello everyone", cfg, 1, (1, 2)))


class EveryoneHereDefaultActionTests(unittest.TestCase):
    def test_broadcast_mention_default_alerts_deletes_and_timeouts(self):
        from security_automod import get_automod_config
        config = validate_config("everyone_here", default_config("everyone_here"))
        self.assertEqual(config["punishments"], ["alert", "delete_message", "timeout"])
        self.assertEqual(config["timeout_seconds"], 300)

    def test_other_automod_rules_keep_existing_default_actions(self):
        config = validate_config("spam", default_config("spam"))
        self.assertEqual(config["punishments"], ["alert", "delete_message"])
