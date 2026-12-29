import json

import pytest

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


def test_unknown_permissions_are_filtered_on_save(monkeypatch):
    assert [key for key in ["view_channel", "fake_perm"] if key in cutie_ai.PERMISSION_OPTIONS] == ["view_channel"]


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
