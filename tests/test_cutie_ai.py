import cutie_ai


def test_permission_options_are_valid_discord_permission_names():
    assert "administrator" in cutie_ai.PERMISSION_OPTIONS
    assert "manage_roles" in cutie_ai.PERMISSION_OPTIONS
    assert "manage_channels" in cutie_ai.PERMISSION_OPTIONS
    assert "view_audit_log" in cutie_ai.PERMISSION_OPTIONS
    assert len(cutie_ai.PERMISSION_OPTIONS) <= 25


def test_permission_summary_supports_optional_administrator():
    settings = {"administrator_requested": 1, "selected_permissions": []}
    assert "Administrator" in cutie_ai.selected_permission_summary(settings)

    settings = {"administrator_requested": 0, "selected_permissions": ["view_channel", "send_messages"]}
    summary = cutie_ai.selected_permission_summary(settings)
    assert "View Channels" in summary
    assert "Send Messages" in summary


def test_system_prompt_never_claims_to_be_human():
    prompt = cutie_ai._system_prompt(owner_mode=False, fun_enabled=True)
    assert "never claim to be a real human" in prompt
    assert "friendly roasts" in prompt


def test_owner_prompt_has_approval_and_coding_guardrails():
    prompt = cutie_ai._system_prompt(owner_mode=True, fun_enabled=False)
    assert "server owner" in prompt
    assert "owner approval" in prompt
    assert "discord.py coding" in prompt
    assert "do not claim to have scanned" in prompt


def test_owner_action_parser_supports_role_and_channel_creation():
    role = cutie_ai.parse_owner_action("create role Community Helper")
    channel = cutie_ai.parse_owner_action("create channel ai-help")
    assert role["kind"] == "create_role"
    assert role["name"] == "Community Helper"
    assert channel["kind"] == "create_channel"
    assert channel["name"] == "ai-help"


def test_owner_action_parser_supports_delete_and_permission_changes():
    delete_role = cutie_ai.parse_owner_action("delete role 123456789012345678")
    delete_channel = cutie_ai.parse_owner_action("delete channel 123456789012345678")
    permission = cutie_ai.parse_owner_action("set permission 123456789012345678 234567890123456789 send_messages allow")
    assert delete_role["kind"] == "delete_role"
    assert delete_channel["kind"] == "delete_channel"
    assert permission["kind"] == "set_channel_permission"
    assert permission["allow"] is True


def test_owner_action_parser_rejects_unapproved_or_unsafe_syntax():
    assert cutie_ai.parse_owner_action("give administrator to everyone") is None
    assert cutie_ai.parse_owner_action("set permission 123456789012345678 234567890123456789 administrator allow") is None
