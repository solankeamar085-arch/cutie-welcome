import unittest

import cutie_ai


class CutieAITests(unittest.TestCase):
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

    def test_natural_owner_action_routes_to_approval_action_parser(self):
        role = cutie_ai.parse_owner_chat_action("create a role named Test Cute", None)
        channel = cutie_ai.parse_owner_chat_action("create text channel named cute-test", None)
        prefixed_role = cutie_ai.parse_owner_chat_action("Cutie, create a role named CUTIE AI Test", None)
        polite_role = cutie_ai.parse_owner_chat_action("Cutie, please create a role named Test Cute", None)
        mention_role = cutie_ai.parse_owner_chat_action("<@123456789012345678> create a role named Test Cute", None)
        self.assertEqual(prefixed_role["name"], "CUTIE AI Test")
        self.assertEqual(polite_role["name"], "Test Cute")
        self.assertEqual(mention_role["name"], "Test Cute")
        self.assertEqual(role["kind"], "create_role")
        self.assertEqual(role["name"], "Test Cute")
        self.assertEqual(channel["kind"], "create_channel")
        self.assertEqual(channel["name"], "cute-test")

    def test_live_owner_tool_intent_detection(self):
        self.assertTrue(cutie_ai.is_channel_list_request("fetch the first 15 text channels and names and ids"))
        self.assertTrue(cutie_ai.is_channel_list_request("show channel list"))
        self.assertFalse(cutie_ai.is_channel_list_request("tell me a joke"))
        self.assertTrue(cutie_ai.is_bulk_channel_delete_request("delete the first 15 channels"))
        self.assertTrue(cutie_ai.is_bulk_channel_delete_request("delete 15 text channels"))
        self.assertFalse(cutie_ai.is_bulk_channel_delete_request("delete one channel"))

    def test_owner_action_parser_supports_role_and_channel_creation(self):
        role = cutie_ai.parse_owner_action("create role Community Helper")
        channel = cutie_ai.parse_owner_action("create channel ai-help")
        self.assertEqual(role["kind"], "create_role")
        self.assertEqual(role["name"], "Community Helper")
        self.assertEqual(channel["kind"], "create_channel")
        self.assertEqual(channel["name"], "ai-help")
        rename = cutie_ai.parse_owner_action("rename channel 123456789012345678 to AI Help")
        move = cutie_ai.parse_owner_action("move channel 123456789012345678 to category 234567890123456789")
        self.assertEqual(rename["kind"], "rename_channel")
        self.assertEqual(rename["name"], "ai-help")
        self.assertEqual(move["kind"], "move_channel")
        self.assertEqual(move["category_id"], 234567890123456789)

    def test_owner_action_parser_supports_delete_and_permission_changes(self):
        delete_role = cutie_ai.parse_owner_action("delete role 123456789012345678")
        delete_channel = cutie_ai.parse_owner_action("delete channel 123456789012345678")
        permission = cutie_ai.parse_owner_action("set permission 123456789012345678 234567890123456789 send_messages allow")
        self.assertEqual(delete_role["kind"], "delete_role")
        self.assertEqual(delete_channel["kind"], "delete_channel")
        self.assertEqual(permission["kind"], "set_channel_permission")
        role_permission = cutie_ai.parse_owner_action("set role permission 234567890123456789 manage_messages allow")
        self.assertEqual(role_permission["kind"], "set_role_permission")
        self.assertTrue(role_permission["allow"])
        self.assertIsNone(cutie_ai.parse_owner_action("set role permission 234567890123456789 manage_messages reset"))
        reset = cutie_ai.parse_owner_action("set permission 123456789012345678 234567890123456789 send_messages reset")
        self.assertTrue(permission["allow"])
        self.assertIsNone(reset["allow"])
        self.assertEqual(reset["kind"], "set_channel_permission")

    def test_owner_action_parser_supports_category_create_and_delete(self):
        create = cutie_ai.parse_owner_action("create category AI Test")
        delete = cutie_ai.parse_owner_action("delete category 123456789012345678")
        self.assertEqual(create["kind"], "create_category")
        self.assertEqual(create["name"], "AI Test")
        self.assertEqual(delete["kind"], "delete_category")
        self.assertEqual(delete["category_id"], 123456789012345678)

    def test_owner_chat_parser_supports_create_category_and_move_to_general_category(self):
        from types import SimpleNamespace
        category = SimpleNamespace(id=222222222222222222, name="Main")
        general = SimpleNamespace(id=333333333333333333, name="general", category=category)
        target = SimpleNamespace(id=111111111111111111, name="cutie-ai-verified", category=None)
        guild = SimpleNamespace(categories=[category], text_channels=[general, target])
        create = cutie_ai.parse_owner_chat_action("Cutie, create a category named AI Test", guild)
        move = cutie_ai.parse_owner_chat_action("Cutie, move channel #cutie-ai-verified to the same category as #general", guild)
        self.assertEqual(create["kind"], "create_category")
        self.assertEqual(move["kind"], "move_channel")
        self.assertEqual(move["channel_id"], target.id)
        self.assertEqual(move["category_id"], category.id)

    def test_owner_action_parser_supports_role_rename_and_category_delete_ids(self):
        rename = cutie_ai.parse_owner_action("rename role 123456789012345678 to Helper Team")
        delete_category = cutie_ai.parse_owner_action("delete category 123456789012345678")
        self.assertEqual(rename["kind"], "rename_role")
        self.assertEqual(rename["name"], "Helper Team")
        self.assertEqual(delete_category["kind"], "delete_category")
        self.assertEqual(delete_category["category_id"], 123456789012345678)

    def test_owner_chat_parser_resolves_role_and_channel_names_for_permission_edits(self):
        from types import SimpleNamespace
        role = SimpleNamespace(id=222222222222222222, name="Test Cute")
        channel = SimpleNamespace(id=111111111111111111, name="cutie-ai-verified")
        guild = SimpleNamespace(roles=[role], channels=[channel], text_channels=[channel], categories=[])
        rename = cutie_ai.parse_owner_chat_action("Cutie, rename role Test Cute to Cute Helper", guild)
        delete = cutie_ai.parse_owner_chat_action("Cutie, delete role Test Cute", guild)
        role_permission = cutie_ai.parse_owner_chat_action("Cutie, set role Test Cute permission send_messages allow", guild)
        channel_permission = cutie_ai.parse_owner_chat_action("Cutie, set permission for role Test Cute in channel cutie-ai-verified view_channel deny", guild)
        self.assertEqual(rename["kind"], "rename_role")
        self.assertEqual(delete["kind"], "delete_role")
        self.assertEqual(role_permission["kind"], "set_role_permission")
        self.assertEqual(channel_permission["kind"], "set_channel_permission")
        self.assertEqual(channel_permission["role_id"], role.id)
        self.assertEqual(channel_permission["channel_id"], channel.id)

    def test_owner_action_parser_rejects_unapproved_or_unsafe_syntax(self):
        self.assertIsNone(cutie_ai.parse_owner_action("give administrator to everyone"))
        self.assertIsNone(cutie_ai.parse_owner_action("set permission 123456789012345678 234567890123456789 administrator allow"))
        self.assertIsNone(cutie_ai.parse_owner_action("set permission 123456789012345678 234567890123456789 manage_roles allow"))
        self.assertIsNone(cutie_ai.parse_owner_action("set role permission 234567890123456789 not_a_permission allow"))

    def test_exact_channel_role_permission_profile_allow_deny_and_reset(self):
        action = cutie_ai.parse_owner_action(
            "set channel role 123456789012345678 in channel 234567890123456789 "
            "permissions allow view_channel,send_messages,read_message_history deny manage_messages"
        )
        self.assertEqual(action["kind"], "set_channel_permission_profile")
        self.assertEqual(action["role_id"], 123456789012345678)
        self.assertEqual(action["channel_id"], 234567890123456789)
        self.assertEqual(action["allow_permissions"], ["view_channel", "send_messages", "read_message_history"])
        self.assertEqual(action["deny_permissions"], ["manage_messages"])
        self.assertIn("RESET all other channel permission flags to inherited", action["summary"])

    def test_exact_channel_role_permission_profile_rejects_duplicates_and_unknowns(self):
        self.assertIsNone(cutie_ai.parse_owner_action(
            "set channel role 123456789012345678 in channel 234567890123456789 "
            "permissions allow view_channel,view_channel deny manage_messages"
        ))
        self.assertIsNone(cutie_ai.parse_owner_action(
            "set channel role 123456789012345678 in channel 234567890123456789 "
            "permissions allow view_channel,unknown_permission"
        ))

    def test_natural_owner_chat_resolves_exact_channel_role_profile_by_names(self):
        from types import SimpleNamespace
        role = SimpleNamespace(id=222222222222222222, name="Test Cute")
        channel = SimpleNamespace(id=111111111111111111, name="cutie-ai-verified")
        guild = SimpleNamespace(roles=[role], channels=[channel], text_channels=[channel], categories=[])
        action = cutie_ai.parse_owner_chat_action(
            "Cutie, set channel permissions for role Test Cute in #cutie-ai-verified "
            "allow view_channel,send_messages deny manage_messages", guild
        )
        self.assertEqual(action["kind"], "set_channel_permission_profile")
        self.assertEqual(action["role_id"], role.id)
        self.assertEqual(action["channel_id"], channel.id)
        self.assertEqual(action["allow_permissions"], ["view_channel", "send_messages"])
        self.assertEqual(action["deny_permissions"], ["manage_messages"])

    def test_ai_test_helper_role_profile_is_allowlisted_and_non_admin(self):
        action = cutie_ai.parse_owner_action(
            "create role AI Test Helper with permissions view_channel, send_messages, read_message_history, use_application_commands"
        )
        self.assertEqual(action["kind"], "create_role")
        self.assertEqual(action["name"], "AI Test Helper")
        permissions = cutie_ai.discord.Permissions(action["permissions"])
        self.assertTrue(permissions.view_channel)
        self.assertTrue(permissions.send_messages)
        self.assertTrue(permissions.read_message_history)
        self.assertTrue(permissions.use_application_commands)
        self.assertFalse(permissions.administrator)
        self.assertFalse(permissions.manage_guild)
        self.assertFalse(permissions.manage_roles)
        self.assertFalse(permissions.manage_channels)

    def test_custom_role_profile_rejects_elevated_and_unknown_permissions(self):
        self.assertIsNone(cutie_ai.parse_owner_action(
            "create role Unsafe Helper with permissions administrator, view_channel"
        ))
        self.assertIsNone(cutie_ai.parse_owner_action(
            "create role Helper with permissions view_channel, unknown_permission"
        ))

    def test_natural_language_routes_ai_test_helper_profile(self):
        action = cutie_ai.parse_owner_chat_action(
            "Cutie, create a role named AI Test Helper with permissions view_channel, send_messages, read_message_history, use_application_commands",
            None,
        )
        self.assertEqual(action["kind"], "create_role")
        self.assertEqual(action["name"], "AI Test Helper")
        self.assertIn("Administrator and management permissions are explicitly OFF", action["summary"])


if __name__ == "__main__":
    unittest.main()
