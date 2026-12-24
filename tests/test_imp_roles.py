import unittest

import imp_roles


class ImportantRolesPresetTests(unittest.TestCase):
    def test_exactly_fourteen_role_presets(self):
        self.assertEqual(len(imp_roles.ROLE_DEFINITIONS), 14)

    def test_each_preset_has_unique_emoji_prefix_and_name(self):
        names = [name for name, _ in imp_roles.ROLE_DEFINITIONS]
        emojis = [name.split(" ", 1)[0] for name in names]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(emojis), len(set(emojis)))

    def test_only_owner_has_full_administrator_permission(self):
        admin_roles = [name for name, perms in imp_roles.ROLE_DEFINITIONS if perms.administrator]
        self.assertEqual(admin_roles, ["👑 Owner"])

    def test_mute_role_preset_starts_without_extra_permissions(self):
        perms = dict(imp_roles.ROLE_DEFINITIONS)["🔇 Mute Role"]
        self.assertFalse(perms.send_messages)
        self.assertFalse(perms.speak)
        self.assertFalse(perms.add_reactions)

    def test_bot_preset_has_basic_bot_permissions_not_admin(self):
        perms = dict(imp_roles.ROLE_DEFINITIONS)["🤖 Bot Role"]
        self.assertTrue(perms.view_channels)
        self.assertTrue(perms.send_messages)
        self.assertTrue(perms.embed_links)
        self.assertFalse(perms.administrator)


if __name__ == "__main__":
    unittest.main()
