import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import security
import security_staff


class SecuritySettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "security.sqlite3"
        self.data_dir = Path(self.temp_dir.name) / "data"
        self.db_patch = patch.object(security, "DB_PATH", self.db_path)
        self.data_patch = patch.object(security, "DATA_DIR", self.data_dir)
        self.staff_db_patch = patch.object(security_staff, "DB_PATH", self.db_path)
        self.db_patch.start()
        self.data_patch.start()
        self.staff_db_patch.start()
        asyncio.run(security.init_db())

    def tearDown(self):
        self.db_patch.stop()
        self.data_patch.stop()
        self.staff_db_patch.stop()
        self.temp_dir.cleanup()

    def test_default_settings_are_safe_and_empty(self):
        settings = asyncio.run(security.get_security_settings(101))
        self.assertEqual(settings["guild_id"], 101)
        self.assertIsNone(settings["log_channel_id"])
        self.assertEqual(settings["auto_setup_completed"], 0)

    def test_log_channel_settings_persist_and_update(self):
        asyncio.run(security.save_log_setup(101, 202, 303, {
            "quarantine": 404, "prime": 405, "unbypassable": 406,
        }))
        settings = asyncio.run(security.get_security_settings(101))
        self.assertEqual(settings["log_channel_id"], 202)
        self.assertEqual(settings["log_category_id"], 303)
        self.assertEqual(settings["auto_setup_completed"], 1)
        self.assertEqual(settings["quarantine_role_id"], 404)
        self.assertEqual(settings["prime_security_role_id"], 405)
        self.assertEqual(settings["unbypassable_security_role_id"], 406)
        asyncio.run(security.save_log_setup(101, 204, 304))
        updated = asyncio.run(security.get_security_settings(101))
        self.assertEqual(updated["log_channel_id"], 204)
        self.assertEqual(updated["log_category_id"], 304)
        # A channel-only update must not erase previously persisted role IDs.
        self.assertEqual(updated["quarantine_role_id"], 404)
        self.assertEqual(updated["prime_security_role_id"], 405)
        self.assertEqual(updated["unbypassable_security_role_id"], 406)

    def test_shared_category_is_not_reused_for_security_acl(self):
        existing_log = MagicMock()
        existing_log.id = 10
        unrelated_channel = MagicMock()
        unrelated_channel.id = 11
        category = MagicMock()
        category.channels = [existing_log, unrelated_channel]
        self.assertTrue(security._category_has_other_channels(category, existing_log))

    def test_category_with_only_security_log_can_be_reused(self):
        existing_log = MagicMock()
        existing_log.id = 10
        category = MagicMock()
        category.channels = [existing_log]
        self.assertFalse(security._category_has_other_channels(category, existing_log))

    def test_empty_category_can_be_reused(self):
        category = MagicMock()
        category.channels = []
        self.assertFalse(security._category_has_other_channels(category, None))

    def test_missing_category_does_not_trigger_shared_category_guard(self):
        self.assertFalse(security._category_has_other_channels(None, None))


    def test_auto_setup_moves_existing_log_out_of_shared_category(self):
        guild = MagicMock(spec=discord.Guild)
        guild.id = 777
        guild.default_role = MagicMock(spec=discord.Role)
        guild.owner = MagicMock(spec=discord.Member)
        guild.me = MagicMock(spec=discord.Member)
        guild.me.guild_permissions.manage_channels = True
        guild.text_channels = []
        guild.roles = []

        log_channel = MagicMock(spec=discord.TextChannel)
        log_channel.id = 10
        log_channel.name = security.LOG_CHANNEL_NAME
        shared_category = MagicMock(spec=discord.CategoryChannel)
        shared_category.id = 20
        shared_category.name = security.LOG_CATEGORY_NAME
        shared_category.channels = [log_channel, MagicMock(id=11)]
        log_channel.category = shared_category
        guild.text_channels = [log_channel]
        guild.categories = [shared_category]
        guild.get_channel = MagicMock(return_value=None)
        guild.get_role = MagicMock(return_value=None)

        dedicated_category = MagicMock(spec=discord.CategoryChannel)
        dedicated_category.id = 30
        guild.create_category = AsyncMock(return_value=dedicated_category)
        guild.create_role = AsyncMock(side_effect=[
            MagicMock(id=40), MagicMock(id=41), MagicMock(id=42),
        ])
        log_channel.edit = AsyncMock()

        channel, created = asyncio.run(security.auto_create_security_logs(guild))

        self.assertIs(channel, log_channel)
        self.assertFalse(created)
        guild.create_category.assert_awaited_once()
        shared_category.edit.assert_not_awaited()
        log_channel.edit.assert_awaited_once()
        self.assertIs(log_channel.edit.await_args.kwargs["category"], dedicated_category)
        saved = asyncio.run(security.get_security_settings(guild.id))
        self.assertEqual(saved["log_category_id"], dedicated_category.id)
        self.assertEqual(saved["log_channel_id"], log_channel.id)

    def test_saved_role_ids_use_the_correct_database_columns(self):
        self.assertEqual(security.ROLE_SETTING_KEYS, {
            "quarantine": "quarantine_role_id",
            "prime": "prime_security_role_id",
            "unbypassable": "unbypassable_security_role_id",
        })
        settings = {
            "quarantine_role_id": 404,
            "prime_security_role_id": 405,
            "unbypassable_security_role_id": 406,
        }
        self.assertEqual(
            {key: settings[column] for key, column in security.ROLE_SETTING_KEYS.items()},
            {"quarantine": 404, "prime": 405, "unbypassable": 406},
        )

    def test_role_names_are_exact_and_safe_defaults_are_documented(self):
        self.assertEqual(security.QUARANTINE_ROLE_NAME, "[ Z+Cutie's Quarantine ]")
        self.assertEqual(security.PRIME_SECURITY_ROLE_NAME, "Cutie Prime Security™")
        self.assertEqual(security.UNBYPASSABLE_SECURITY_ROLE_NAME, "Cutie Unbypassable Security™")
        self.assertEqual(len(security.SECURITY_ROLE_NAMES), 3)

    def test_staff_log_overwrites_are_read_only_and_exclude_quarantine(self):
        prime = MagicMock(spec=discord.Role)
        unbypassable = MagicMock(spec=discord.Role)
        quarantine = MagicMock(spec=discord.Role)
        roles = {101: prime, 102: unbypassable, 103: quarantine}
        guild = MagicMock(spec=discord.Guild)
        guild.get_role.side_effect = roles.get

        overwrites = security._staff_log_overwrites(guild, {
            "prime": 101, "unbypassable": 102, "quarantine": 103,
        })

        self.assertEqual(set(overwrites), {prime, unbypassable})
        for permissions in overwrites.values():
            self.assertTrue(permissions.view_channel)
            self.assertTrue(permissions.read_message_history)
            self.assertFalse(permissions.send_messages)
        self.assertNotIn(quarantine, overwrites)

    def test_case_history_view_starts_with_next_disabled_until_page_count_known(self):
        view = security.ModerationCaseHistoryView(101, 55, page=0)
        self.assertTrue(view.previous.disabled)
        self.assertTrue(view.next.disabled)

    def test_panel_includes_auto_setup_control(self):
        view = security.SecurityPanel(101)
        labels = [item.label for item in view.children]
        self.assertIn("Auto Setup", labels)
        self.assertIn("AntiNuke", labels)
        self.assertIn("Automod", labels)
        self.assertIn("Moderation", labels)
        self.assertIn("Whitelist", labels)
        self.assertIn("Staff Permissions", labels)

    def test_security_embed_explains_auto_setup(self):
        guild = MagicMock(spec=discord.Guild)
        embed = security.security_embed(guild)
        self.assertIn("Auto Setup", embed.description)
        self.assertIn("private security logs", embed.description.lower())

    def test_moderate_response_escapes_markdown_and_suppresses_mentions(self):
        async def run():
            interaction = MagicMock()
            interaction.guild = MagicMock()
            interaction.guild.id = 101
            interaction.guild.owner_id = 1
            interaction.user.id = 55
            interaction.user.roles = []
            interaction.response.defer = AsyncMock()
            interaction.followup.send = AsyncMock()
            target = MagicMock()
            target.mention = "<@77>"
            reason = "**urgent** @everyone `test`"
            with patch.object(security, "_case_permission", AsyncMock(return_value=True)), \
                 patch.object(security_staff, "staff_permission_allowed", AsyncMock(return_value=True)), \
                 patch("security_moderation.execute_member_action", AsyncMock(return_value=42)):
                await security.moderate_member.callback(interaction, target, "warn", reason)
            interaction.followup.send.assert_awaited_once()
            sent = interaction.followup.send.await_args
            self.assertIn(discord.utils.escape_markdown(reason[:500]), sent.args[0])
            self.assertNotIn(reason, sent.args[0])
            self.assertEqual(sent.kwargs["allowed_mentions"].to_dict(), discord.AllowedMentions.none().to_dict())
        asyncio.run(run())


    def test_auto_setup_applies_staff_read_only_overwrites_to_category_and_channel(self):
        guild = MagicMock(spec=discord.Guild)
        guild.id = 778
        guild.default_role = MagicMock(spec=discord.Role)
        guild.owner = MagicMock(spec=discord.Member)
        guild.me = MagicMock(spec=discord.Member)
        guild.me.guild_permissions.manage_channels = True
        log_channel = MagicMock(spec=discord.TextChannel)
        log_channel.id = 50
        log_channel.name = security.LOG_CHANNEL_NAME
        category = MagicMock(spec=discord.CategoryChannel)
        category.id = 60
        category.name = security.LOG_CATEGORY_NAME
        category.channels = [log_channel]
        custom_staff_role = MagicMock(spec=discord.Role)
        custom_staff_overwrite = discord.PermissionOverwrite(view_channel=True, send_messages=False)
        category.overwrites = {custom_staff_role: custom_staff_overwrite}
        log_channel.category = category
        # A custom member/role ACL on the reused channel must survive setup too.
        custom_channel_role = MagicMock(spec=discord.Role)
        custom_channel_overwrite = discord.PermissionOverwrite(view_channel=True, send_messages=False)
        log_channel.overwrites = {custom_channel_role: custom_channel_overwrite}
        guild.text_channels = [log_channel]
        guild.categories = [category]
        guild.roles = []
        created_roles = [MagicMock(spec=discord.Role) for _ in range(3)]
        for role, role_id in zip(created_roles, (70, 71, 72)):
            role.id = role_id
        role_map = {role.id: role for role in created_roles}
        guild.get_channel = MagicMock(return_value=None)
        guild.get_role = MagicMock(side_effect=role_map.get)
        guild.create_role = AsyncMock(side_effect=created_roles)
        log_channel.edit = AsyncMock()
        category.edit = AsyncMock()

        channel, created = asyncio.run(security.auto_create_security_logs(guild))

        self.assertIs(channel, log_channel)
        self.assertFalse(created)
        # First edits secure the base ACL; later edits add staff role access.
        category_staff_acl = category.edit.await_args_list[-1].kwargs["overwrites"]
        channel_staff_acl = log_channel.edit.await_args_list[-1].kwargs["overwrites"]
        category_base_acl = category.edit.await_args_list[0].kwargs["overwrites"]
        channel_base_acl = log_channel.edit.await_args_list[0].kwargs["overwrites"]
        for acl in (category_base_acl, channel_base_acl):
            self.assertFalse(acl[guild.default_role].view_channel)
            self.assertTrue(acl[guild.me].view_channel)
            self.assertTrue(acl[guild.owner].view_channel)
        # Existing explicit staff access is retained on the category instead
        # of being silently removed by Auto Setup.
        self.assertEqual(category_base_acl[custom_staff_role], custom_staff_overwrite)
        self.assertEqual(channel_base_acl[custom_channel_role], custom_channel_overwrite)
        for acl in (category_staff_acl, channel_staff_acl):
            self.assertIn(created_roles[1], acl)
            self.assertIn(created_roles[2], acl)
            self.assertNotIn(created_roles[0], acl)
            for role in (created_roles[1], created_roles[2]):
                self.assertTrue(acl[role].view_channel)
                self.assertTrue(acl[role].read_message_history)
                self.assertFalse(acl[role].send_messages)


if __name__ == "__main__":
    unittest.main()
