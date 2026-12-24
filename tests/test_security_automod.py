import unittest
import json
from unittest.mock import AsyncMock, patch
from security_automod import RULES, DEFAULT, validate_config, get_all_automod_configs

class AutomodConfigValidationTests(unittest.TestCase):
    def test_all_rules_accept_safe_defaults(self):
        for rule in RULES:
            with self.subTest(rule=rule):
                self.assertFalse(validate_config(rule, DEFAULT)["enabled"])

    def test_enabled_requires_boolean(self):
        with self.assertRaises(ValueError):
            validate_config("spam", {**DEFAULT, "enabled": "yes"})

    def test_threshold_bounds(self):
        for value in (1, 101):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_config("spam", {**DEFAULT, "threshold": value})

    def test_rejects_unknown_punishment(self):
        with self.assertRaises(ValueError):
            validate_config("spam", {**DEFAULT, "punishments": ["alert", "execute"]})

    def test_action_duplicates_removed(self):
        result = validate_config("spam", {**DEFAULT, "punishments": ["alert", "alert", "delete_message"]})
        self.assertEqual(result["punishments"], ["alert", "delete_message"])

    def test_word_list_limits_and_normalizes(self):
        result = validate_config("bad_words", {**DEFAULT, "words": [" BAD ", "bad"]})
        self.assertEqual(result["words"], ["bad"])
        with self.assertRaises(ValueError):
            validate_config("bad_words", {**DEFAULT, "words": ["x"] * 201})

    def test_word_list_total_length_fits_discord_ui_field(self):
        values = [f"{i}-" + "x" * 90 for i in range(11)]
        with self.assertRaises(ValueError):
            validate_config("bad_words", {**DEFAULT, "words": values})

    def test_batch_loader_returns_safe_defaults_for_all_rules_on_empty_db(self):
        cursor = AsyncMock()
        cursor.fetchall.return_value = []
        db = AsyncMock()
        db.execute.return_value = cursor
        class FakeConnection:
            async def __aenter__(self): return db
            async def __aexit__(self, *args): return False
        with patch("security_automod.aiosqlite.connect", return_value=FakeConnection()):
            configs = __import__("asyncio").run(get_all_automod_configs(123))
        self.assertEqual(set(configs), set(RULES))
        self.assertTrue(all(not cfg["enabled"] for cfg in configs.values()))

    def test_batch_loader_disables_corrupt_entry_and_preserves_valid_rule(self):
        cursor = AsyncMock()
        cursor.fetchall.return_value = [("spam", "{broken json"), ("mentions", json.dumps({**DEFAULT, "enabled": True}))]
        db = AsyncMock()
        db.execute.return_value = cursor
        class FakeConnection:
            async def __aenter__(self): return db
            async def __aexit__(self, *args): return False
        with patch("security_automod.aiosqlite.connect", return_value=FakeConnection()):
            configs = __import__("asyncio").run(get_all_automod_configs(123))
        self.assertFalse(configs["spam"]["enabled"])
        self.assertTrue(configs["mentions"]["enabled"])
        self.assertFalse(configs["links"]["enabled"])

    def test_unknown_rule_rejected(self):
        with self.assertRaises(ValueError):
            validate_config("made_up", DEFAULT)

if __name__ == "__main__":
    unittest.main()


class AutomodAlertChannelConfigTests(unittest.TestCase):
    def test_alert_channel_id_accepts_positive_integer_or_none(self):
        self.assertIsNone(validate_config("spam", {**DEFAULT, "alert_channel_id": None})["alert_channel_id"])
        self.assertEqual(validate_config("spam", {**DEFAULT, "alert_channel_id": 123456789})["alert_channel_id"], 123456789)

    def test_alert_channel_id_rejects_invalid_values(self):
        for value in (0, -1, True, "123456789"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_config("spam", {**DEFAULT, "alert_channel_id": value})
