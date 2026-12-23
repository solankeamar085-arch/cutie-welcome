\" + text", source)
        self.assertIn('label="Test Level-Up"', source)
        self.assertIn("content=i.user.mention + \"\\n\" + message_text", source)
        self.assertIn("AllowedMentions(users=[i.user], roles=False, everyone=False)", source)

if __name__ == "__main__":
    unittest.main()


    def test_level_rewards_use_role_picker_and_allow_adding_more(self):
        source = Path(leveling.__file__).read_text(encoding="utf-8")
        self.assertIn("class RewardRoleSelect(discord.ui.RoleSelect)", source)
        self.assertIn("label=\"Add Another Role\"", source)
        self.assertIn("view=RewardRolePicker(self.guild_id, level)", source)
        self.assertNotIn('role_id = discord.ui.TextInput(label="Role ID', source)

    def test_ranked_card_has_direct_file_upload_not_url_field(self):
        source = Path(leveling.__file__).read_text(encoding="utf-8")
        self.assertIn("class RankedBannerUploadModal", source)
        self.assertIn("discord.ui.FileUpload", source)
        self.assertIn('label="Upload Banner"', source)
        self.assertNotIn('banner = discord.ui.TextInput(label="Banner image URL', source)
