import unittest\nfrom unittest.mock import AsyncMock, patch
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

    def test_batch_loader_returns_safe_defaults_for_all_rules_on_empty_db(self):\n        cursor = AsyncMock()\n        cursor.fetchall.return_value = []\n        db = AsyncMock()\n        db.execute.return_value = cursor\n        class FakeConnection:\n            async def __aenter__(self): return db\n            async def __aexit__(self, *args): return False\n        with patch("security_automod.aiosqlite.connect", return_value=FakeConnection()):\n            configs = __import__("asyncio").run(get_all_automod_configs(123))\n        self.assertEqual(set(configs), set(RULES))\n        self.assertTrue(all(not cfg["enabled"] for cfg in configs.values()))\n\n    def test_unknown_rule_rejected(self):
        with self.assertRaises(ValueError):
            validate_config("made_up", DEFAULT)

if __name__ == "__main__":
    unittest.main()
