import unittest

import imp_roles


class ImportantRolesPresetTests(unittest.TestCase):
    def test_exactly_fourteen_role_presets(self):
        self.assertEqual(len(imp_roles.ROLE_DEFINITIONS), 14)

    def test_role_names_are_unique(self):
        names = [name for name, _ in imp_roles.ROLE_DEFINITIONS]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), imp_roles.ROLE_NAMES)

    def test_only_owner_preset_has_administrator_permission(self):
        admin_roles = [name for name, perms in imp_roles.ROLE_DEFINITIONS if perms.administrator]
        self.assertEqual(admin_roles, ["👑 Owner"])

    def test_high_privilege_presets_are_owner_only(self):
        self.assertEqual(
            imp_roles.OWNER_ONLY_NAMES,
            {"👑 Owner", "🏛️ Founder", "🤝 Co-Founder", "🛡️ Admin", "⚙️ Administrator"},
        )

    def test_mute_role_starts_with_no_permissions(self):
        perms = dict(imp_roles.ROLE_DEFINITIONS)["🔇 Mute Role"]
        self.assertEqual(perms.value, 0)

    def test_bot_role_has_basic_permissions_not_admin(self):
        perms = dict(imp_roles.ROLE_DEFINITIONS)["🤖 Bot Role"]
        self.assertTrue(perms.view_channel)
        self.assertTrue(perms.send_messages)
        self.assertTrue(perms.embed_links)
        self.assertFalse(perms.administrator)

    def test_command_is_nested_under_imp_group(self):
        class DummyTree:
            def __init__(self):
                self.commands = []
            def add_command(self, command):
                self.commands.append(command)

        class DummyBot:
            def __init__(self):
                self.tree = DummyTree()

        bot = DummyBot()
        imp_roles.register_command(bot)
        self.assertEqual(len(bot.tree.commands), 1)
        group = bot.tree.commands[0]
        self.assertEqual(group.name, "imp")
        self.assertEqual([command.name for command in group.commands], ["roles", "logs"])


if __name__ == "__main__":
    unittest.main()
