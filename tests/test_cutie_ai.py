import asyncio
import unittest

import cutie_ai


class CutieAITests(unittest.TestCase):

    def test_ai_provider_defaults_to_gemini_and_exposes_two_choices(self):
        self.assertEqual(cutie_ai.DEFAULTS["ai_provider"], "gemini")
        self.assertEqual(cutie_ai.AI_PROVIDER_OPTIONS["gemini"], "First AI • Gemini")
        self.assertEqual(cutie_ai.AI_PROVIDER_OPTIONS["groq"], "Second AI • Groq")
        self.assertEqual(cutie_ai.GROQ_MODEL, "openai/gpt-oss-120b")

    def test_control_panel_restores_saved_permission_selection(self):
        panel = cutie_ai.AIControlPanel(123, {**cutie_ai.DEFAULTS, "selected_permissions": ["manage_roles", "view_channel"]})
        permission_select = next(item for item in panel.children if isinstance(item, cutie_ai.AIPermissionSelect))
        defaults = {option.value: option.default for option in permission_select.options}
        self.assertTrue(defaults["manage_roles"])
        self.assertTrue(defaults["view_channel"])
        self.assertFalse(defaults["send_messages"])

    def test_image_generation_is_bounded_and_has_provider_timeout(self):
        self.assertEqual(cutie_ai.IMAGE_GENERATION_TIMEOUT_SECONDS, 120)
        self.assertEqual(cutie_ai.IMAGE_GENERATION_SEMAPHORE._value, 2)

    def test_image_prompt_validation_trims_and_enforces_length(self):
        self.assertEqual(cutie_ai.validate_image_prompt("  cute cat  "), "cute cat")
        with self.assertRaises(ValueError):
            cutie_ai.validate_image_prompt("   ")
        with self.assertRaises(ValueError):
            cutie_ai.validate_image_prompt("x" * 1001)
        self.assertEqual(cutie_ai.validate_image_prompt("x" * 1000), "x" * 1000)

    def test_generated_image_validation_accepts_supported_types_and_normalizes(self):
        for mime in ("image/png", "image/jpeg", "image/webp"):
            data, normalized = cutie_ai.validate_generated_image(b"image-bytes", mime)
            self.assertEqual(data, b"image-bytes")
            self.assertEqual(normalized, mime)
        data, normalized = cutie_ai.validate_generated_image(b"data", " IMAGE/PNG; charset=binary ")
        self.assertEqual(data, b"data")
        self.assertEqual(normalized, "image/png")

    def test_generated_image_validation_rejects_empty_or_unsupported_payload(self):
        with self.assertRaisesRegex(RuntimeError, "empty image"):
            cutie_ai.validate_generated_image(b"", "image/png")
        with self.assertRaisesRegex(RuntimeError, "unsupported image format"):
            cutie_ai.validate_generated_image(b"image-bytes", "text/html")
        with self.assertRaisesRegex(RuntimeError, "unsupported image format"):
            cutie_ai.validate_generated_image(b"image-bytes", None)

    def test_gemini_model_normalization_uses_current_default_and_api_format(self):
        self.assertEqual(cutie_ai.normalize_gemini_model(None), "gemini-3.5-flash-lite")
        self.assertEqual(cutie_ai.normalize_gemini_model(""), "gemini-3.5-flash-lite")
        self.assertEqual(
            cutie_ai.normalize_gemini_model("  models/gemini-3.5-flash-lite  "),
            "gemini-3.5-flash-lite",
        )
        self.assertEqual(
            cutie_ai.normalize_gemini_model("gemini-3.8-flash"),
            "gemini-3.8-flash",
        )

    def test_permission_options_are_valid_discord_permission_names(self):
        self.assertIn("administrator", cutie_ai.PERMISSION_OPTIONS)
        self.assertIn("manage_roles", cutie_ai.PERMISSION_OPTIONS)
        self.assertIn("manage_channels", cutie_ai.PERMISSION_OPTIONS)
        self.assertIn("view_audit_log", cutie_ai.PERMISSION_OPTIONS)
        self.assertLessEqual(len(cutie_ai.PERMISSION_OPTIONS), 25)

    def test_permission_summary_supports_optional_administrator(self):
        settings = {"administrator_requested": 1, "selected_permissions": []}
        self.assertIn("Administrator", cutie_ai.selected_permission_summary(settings))
        settings = {"administrator_requested": 0, "selected_permissions": ["view_channel", "send_messages"]}
        summary = cutie_ai.selected_permission_summary(settings)
        self.assertIn("View Channels", summary)
        self.assertIn("Send Messages", summary)

    def test_system_prompt_keeps_provider_private_and_avoids_intro(self):
        prompt = cutie_ai._system_prompt(owner_mode=False, fun_enabled=True)
        self.assertIn("Never mention Google, Gemini", prompt)
        self.assertIn("Do not introduce yourself or repeat a greeting", prompt)
        self.assertIn("friendly roasts", prompt)
        self.assertIn("feminine conversational style", prompt)
        self.assertIn("never claim to be a real human", prompt)
        self.assertNotIn("powered by Google Gemini", prompt)

    def test_owner_prompt_has_approval_and_coding_guardrails(self):
        prompt = cutie_ai._system_prompt(owner_mode=True, fun_enabled=False)
        self.assertIn("server owner", prompt)
        self.assertIn("owner approval", prompt)
        self.assertIn("discord.py coding", prompt)
        self.assertIn("do not claim to have scanned", prompt)

    def test_owner_action_parser_supports_role_and_channel_creation(self):
        role = cutie_ai.parse_owner_action("create role Community Helper")
        channel = cutie_ai.parse_owner_action("create channel ai-help")
        self.assertEqual(role["kind"], "create_role")
        self.assertEqual(role["name"], "Community Helper")
        self.assertEqual(channel["kind"], "create_channel")
        self.assertEqual(channel["name"], "ai-help")

    def test_owner_action_parser_supports_delete_and_permission_changes(self):
        delete_role = cutie_ai.parse_owner_action("delete role 123456789012345678")
        delete_channel = cutie_ai.parse_owner_action("delete channel 123456789012345678")
        permission = cutie_ai.parse_owner_action("set permission 123456789012345678 234567890123456789 send_messages allow")
        self.assertEqual(delete_role["kind"], "delete_role")
        self.assertEqual(delete_channel["kind"], "delete_channel")
        self.assertEqual(permission["kind"], "set_channel_permission")
        role_permission = cutie_ai.parse_owner_action("set role permission 234567890123456789 manage_messages allow")
        role_reset = cutie_ai.parse_owner_action("set role permission 234567890123456789 manage_messages reset")
        self.assertEqual(role_permission["kind"], "set_role_permission")
        self.assertTrue(role_permission["allow"])
        self.assertIsNone(role_reset["allow"])
        self.assertIn("RESET means disable this permission flag", role_reset["summary"])
        reset = cutie_ai.parse_owner_action("set permission 123456789012345678 234567890123456789 send_messages reset")
        self.assertTrue(permission["allow"])
        self.assertIsNone(reset["allow"])
        self.assertEqual(reset["kind"], "set_channel_permission")

    def test_owner_role_permission_preview_warns_on_admin_and_high_impact(self):
        admin = cutie_ai.parse_owner_action("set role permission 234567890123456789 administrator allow")
        manage_roles = cutie_ai.parse_owner_action("set role permission 234567890123456789 manage_roles allow")
        send_messages = cutie_ai.parse_owner_action("set role permission 234567890123456789 send_messages allow")
        self.assertIn("HIGH RISK", admin["summary"])
        self.assertIn("Administrator access", admin["summary"])
        self.assertIn("HIGH IMPACT", manage_roles["summary"])
        self.assertNotIn("HIGH IMPACT", send_messages["summary"])

    def test_owner_action_parser_rejects_unapproved_or_unsafe_syntax(self):
        self.assertIsNone(cutie_ai.parse_owner_action("give administrator to everyone"))
        self.assertIsNone(cutie_ai.parse_owner_action("set permission 123456789012345678 234567890123456789 administrator allow"))
        self.assertIsNone(cutie_ai.parse_owner_action("set permission 123456789012345678 234567890123456789 manage_roles allow"))
        self.assertIsNone(cutie_ai.parse_owner_action("set role permission 234567890123456789 not_a_permission allow"))


if __name__ == "__main__":
    unittest.main()


class ProviderConfigurationTests(unittest.IsolatedAsyncioTestCase):
    async def test_groq_missing_key_returns_configuration_message_without_api_call(self):
        original = cutie_ai.GROQ_API_KEY
        cutie_ai.GROQ_API_KEY = ""
        try:
            reply = await cutie_ai._ai_reply("hello", cutie_ai.deque(maxlen=12), False, True, provider="groq")
            self.assertIn("GROQ_API_KEY", reply)
        finally:
            cutie_ai.GROQ_API_KEY = original

    async def test_gemini_missing_key_returns_configuration_message_without_api_call(self):
        original = cutie_ai.GEMINI_API_KEY
        cutie_ai.GEMINI_API_KEY = ""
        try:
            reply = await cutie_ai._ai_reply("hello", cutie_ai.deque(maxlen=12), False, True, provider="gemini")
            self.assertIn("GEMINI_API_KEY", reply)
        finally:
            cutie_ai.GEMINI_API_KEY = original


class ImageConcurrencyCleanupTests(unittest.IsolatedAsyncioTestCase):
    async def test_slot_is_released_only_after_worker_finishes(self):
        semaphore = cutie_ai.IMAGE_GENERATION_SEMAPHORE
        await semaphore.acquire()
        before = semaphore._value
        worker = asyncio.create_task(asyncio.sleep(0.04))
        cleanup = asyncio.create_task(cutie_ai._release_image_slot_when_worker_finishes(worker))
        await asyncio.sleep(0)
        self.assertEqual(semaphore._value, before)
        await cleanup
        self.assertEqual(semaphore._value, before + 1)


class OwnerApprovalViewTests(unittest.TestCase):
    def test_approval_view_disables_both_controls_after_decision(self):
        view = cutie_ai.OwnerActionApprovalView(123, {"kind": "create_role", "name": "Test"})
        self.assertEqual(len(view.children), 2)
        self.assertTrue(all(not item.disabled for item in view.children))
        view._disable_controls()
        self.assertTrue(all(item.disabled for item in view.children))


class ChatHistoryBoundTests(unittest.TestCase):
    def setUp(self):
        cutie_ai.CHAT_HISTORY.clear()
        cutie_ai.CHAT_HISTORY_MAX_KEYS = 3

    def tearDown(self):
        cutie_ai.CHAT_HISTORY.clear()
        cutie_ai.CHAT_HISTORY_MAX_KEYS = 2000

    def test_history_store_is_bounded_and_evicts_least_recent_key(self):
        keys = [(1, 2, user_id) for user_id in (10, 20, 30)]
        for key in keys:
            cutie_ai.get_chat_history(key).append(("User", str(key[2])))
        # Refresh key 10 so key 20 becomes the least-recently-used entry.
        cutie_ai.get_chat_history(keys[0])
        cutie_ai.get_chat_history((1, 2, 40))
        self.assertEqual(len(cutie_ai.CHAT_HISTORY), 3)
        self.assertIn(keys[0], cutie_ai.CHAT_HISTORY)
        self.assertNotIn(keys[1], cutie_ai.CHAT_HISTORY)
        self.assertIn(keys[2], cutie_ai.CHAT_HISTORY)

    def test_each_user_keeps_an_independent_bounded_deque(self):
        first = cutie_ai.get_chat_history((1, 2, 10))
        second = cutie_ai.get_chat_history((1, 2, 20))
        first.extend(("User", str(index)) for index in range(20))
        second.append(("User", "private message"))
        self.assertEqual(len(first), 12)
        self.assertEqual(list(second), [("User", "private message")])



class CooldownPruningTests(unittest.TestCase):
    def test_prune_removes_expired_and_hard_caps_active_entries(self):
        cooldowns = {(1, user): float(user) for user in range(1, 8)}
        cutie_ai.prune_cooldown_map(cooldowns, now=10.0, ttl=6.0, max_entries=3)
        self.assertEqual(len(cooldowns), 3)
        self.assertEqual(set(cooldowns), {(1, 5), (1, 6), (1, 7)})

    def test_prune_keeps_recent_entries_when_under_cap(self):
        cooldowns = {(1, 1): 8.0, (1, 2): 9.5}
        cutie_ai.prune_cooldown_map(cooldowns, now=10.0, ttl=4.0, max_entries=10)
        self.assertEqual(cooldowns, {(1, 1): 8.0, (1, 2): 9.5})
