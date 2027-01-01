from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

import love_fix


def test_risky_permissions_detects_monitored_flags():
    role = SimpleNamespace(
        permissions=discord.Permissions(
            administrator=True,
            manage_guild=True,
            manage_roles=True,
            manage_channels=True,
            ban_members=True,
            kick_members=True,
            manage_webhooks=True,
        )
    )
    assert love_fix.risky_permissions(role) == (
        "Administrator",
        "Manage Server",
        "Manage Roles / permission overrides",
        "Manage Channels",
        "Ban Members",
        "Kick Members",
        "Manage Webhooks",
    )


def test_risky_permissions_ignores_unmonitored_permissions():
    role = SimpleNamespace(permissions=discord.Permissions(send_messages=True, view_channel=True))
    assert love_fix.risky_permissions(role) == ()


@pytest.mark.asyncio
async def test_clear_dangerous_permissions_preserves_unrelated_flags():
    permissions = discord.Permissions(
        administrator=True,
        manage_roles=True,
        send_messages=True,
        view_channel=True,
    )
    role = SimpleNamespace(permissions=permissions, edit=AsyncMock())
    removed = await love_fix.clear_dangerous_permissions(role)

    assert removed == ("Administrator", "Manage Roles / permission overrides")
    edited = role.edit.await_args.kwargs["permissions"]
    assert not edited.administrator
    assert not edited.manage_roles
    assert edited.send_messages
    assert edited.view_channel


def test_role_protection_blocks_everyone_and_managed_roles():
    guild = SimpleNamespace(owner_id=10)
    bot_member = SimpleNamespace(top_role=SimpleNamespace())

    everyone = SimpleNamespace(is_default=lambda: True, managed=False, members=[])
    assert love_fix.role_protection_reason(guild, everyone, bot_member) == "@everyone is protected"

    managed = SimpleNamespace(is_default=lambda: False, managed=True, members=[])
    assert love_fix.role_protection_reason(guild, managed, bot_member) == "managed/integration role"


def test_role_protection_blocks_owner_role_and_higher_roles():
    guild = SimpleNamespace(owner_id=10)
    bot_top = SimpleNamespace()
    bot_member = SimpleNamespace(top_role=bot_top)

    owner_role = SimpleNamespace(
        is_default=lambda: False, managed=False,
        members=[SimpleNamespace(id=10)],
    )
    assert "server owner" in love_fix.role_protection_reason(guild, owner_role, bot_member)

    high_role = SimpleNamespace(
        is_default=lambda: False, managed=False, members=[],
        __ge__=lambda self, other: True,
    )
    # Python special methods are resolved on the class, so use a tiny role class.
    class HighRole:
        def is_default(self):
            return False
        managed = False
        members = []
        def __ge__(self, other):
            return True

    assert "highest role" in love_fix.role_protection_reason(guild, HighRole(), bot_member)
