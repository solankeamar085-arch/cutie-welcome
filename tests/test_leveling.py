import asyncio
import inspect
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import aiosqlite
import leveling


class LevelingTests(unittest.TestCase):
    def test_levelranked_group_callbacks_are_standalone_not_cog_bound(self):
        # Discord supplies the interaction and command options, never a Cog self.
        for name in ("setup", "rank", "leaderboard"):
            command = leveling.level_group.get_command(name)
            self.assertIsNotNone(command)
            params = list(inspect.signature(command.callback).parameters)
            self.assertTrue(params)
            self.assertNotEqual(params[0], "self")
            self.assertEqual(params[0], "interaction")
        self.assertEqual(
            list(inspect.signature(leveling.level_group.get_command("rank").callback).parameters),
            ["interaction", "member"],
        )

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        leveling.DB_PATH = Path(self.temp.name) / "levels.sqlite3"
        asyncio.run(leveling.init_db())

    def tearDown(self):
        self.temp.cleanup()

    def test_level_progress_boundaries_and_multiple_levels(self):
        self.assertEqual(leveling.level_from_xp(0), (0, 0, 100))
        self.assertEqual(leveling.level_from_xp(99), (0, 99, 100))
        self.assertEqual(leveling.level_from_xp(100), (1, 0, leveling.xp_needed(1)))
        total_for_level_3 = sum(leveling.xp_needed(n) for n in range(3))
        self.assertEqual(leveling.level_from_xp(total_for_level_3), (3, 0, leveling.xp_needed(3)))
        self.assertEqual(leveling.level_from_xp(-10), (0, 0, 100))

    def test_rank_tiers_at_thresholds_and_just_below(self):
        cases = [(0, "Unranked"), (1, "Bronze"), (4, "Bronze"), (5, "Silver"),
                 (9, "Silver"), (10, "Gold"), (19, "Gold"), (20, "Platinum"),
                 (29, "Platinum"), (30, "Diamond"), (39, "Diamond"),
                 (40, "Master"), (49, "Master"), (50, "Grandmaster")]
        for level, rank in cases:
            with self.subTest(level=level):
                self.assertEqual(leveling.rank_for_level(level), rank)

    def test_rank_emblems_progress_from_flower_to_birds_and_animals(self):
        expected = {
            "Unranked": "🌱", "Bronze": "🌼", "Silver": "🕊️",
            "Gold": "🦋", "Platinum": "🦚", "Diamond": "🦅",
            "Master": "🐺", "Grandmaster": "🦁",
        }
        for rank, emblem in expected.items():
            with self.subTest(rank=rank):
                self.assertEqual(leveling.rank_emblem(rank), emblem)
        self.assertEqual(leveling.rank_emblem("unknown"), "🌿")

    def test_server_config_isolated_and_saved(self):
        asyncio.run(leveling.save_config(10, enabled=1, xp_min=10, xp_max=20, cooldown=30))
        asyncio.run(leveling.save_config(20, enabled=1, xp_min=5, xp_max=15, cooldown=60))
        self.assertEqual(asyncio.run(leveling.get_config(10))["xp_min"], 10)
        self.assertEqual(asyncio.run(leveling.get_config(20))["xp_min"], 5)
        self.assertEqual(asyncio.run(leveling.get_config(10))["cooldown"], 30)

    def test_xp_cooldown_and_level_up(self):
        first = asyncio.run(leveling.add_message_xp(1, 2, 100, 60))
        second = asyncio.run(leveling.add_message_xp(1, 2, 25, 60))
        self.assertEqual(first, (0, 1, 100))
        self.assertIsNone(second)
        self.assertEqual(asyncio.run(leveling.get_member_xp(1, 2)), 100)

    def test_concurrent_messages_cannot_bypass_xp_cooldown(self):
        async def run():
            results = await asyncio.gather(*[
                leveling.add_message_xp(1, 2, 10, 60) for _ in range(8)
            ])
            awarded = [result for result in results if result is not None]
            self.assertEqual(len(awarded), 1)
            self.assertEqual(await leveling.get_member_xp(1, 2), 10)
        asyncio.run(run())

    def test_format_card_escapes_user_and_server_markdown(self):
        class FakeGuild:
            name = "Server_*_Name"
        class FakeMember:
            mention = "<@123>"
            name = "user_*_name"
            display_name = "display_*_name"
            guild = FakeGuild()
        rendered = leveling.format_card(
            "{user} | {username} | {display_name} | {server}", FakeMember(), 1, "Bronze", 100
        )
        self.assertNotIn("<@123>", rendered)
        self.assertIn(r"display\_\*\_name", rendered)
        self.assertIn(r"user\_\*\_name", rendered)
        self.assertIn(r"display\_\*\_name", rendered)
        self.assertIn(r"Server\_\*\_Name", rendered)

    def test_xp_can_be_awarded_after_cooldown_expires(self):
        async def run():
            with patch("leveling.time.time", return_value=1000):
                first = await leveling.add_message_xp(1, 2, 10, 60)
            with patch("leveling.time.time", return_value=1059):
                blocked = await leveling.add_message_xp(1, 2, 10, 60)
            with patch("leveling.time.time", return_value=1061):
                allowed = await leveling.add_message_xp(1, 2, 10, 60)
            self.assertEqual(first, (0, 0, 10))
            self.assertIsNone(blocked)
            self.assertEqual(allowed, (0, 0, 20))
        asyncio.run(run())

    def test_reward_roles_are_sorted_by_level_and_server_scoped(self):
        async def run():
            await leveling.set_reward(1, 10, 101)
            await leveling.set_reward(1, 5, 100)
            await leveling.set_reward(2, 5, 100)
            self.assertEqual(await leveling.reward_roles(1, 4), [])
            self.assertEqual(await leveling.reward_roles(1, 5), [100])
            self.assertEqual(await leveling.reward_roles(1, 10), [100, 101])
            self.assertEqual(await leveling.reward_roles(2, 5), [100])
        asyncio.run(run())

    def test_reward_role_cannot_be_assigned_twice_in_one_server(self):
        async def run():
            await leveling.set_reward(1, 5, 1234)
            with self.assertRaises(sqlite3.IntegrityError):
                await leveling.set_reward(1, 10, 1234)
            # Same role ID in a different guild is allowed.
            await leveling.set_reward(2, 10, 1234)
        asyncio.run(run())

    def test_reward_can_be_removed(self):
        async def run():
            await leveling.set_reward(1, 5, 1234)
            self.assertEqual(await leveling.reward_roles(1, 5), [1234])
            await leveling.remove_reward(1, 5)
            self.assertEqual(await leveling.reward_roles(1, 5), [])
        asyncio.run(run())

    def test_existing_config_schema_migrates_leaderboard_fields(self):
        async def run():
            async with aiosqlite.connect(leveling.DB_PATH) as db:
                await db.execute("DROP TABLE cutie_level_config")
                await db.execute("""
                    CREATE TABLE cutie_level_config(
                        guild_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
                        xp_min INTEGER NOT NULL DEFAULT 15, xp_max INTEGER NOT NULL DEFAULT 25,
                        cooldown INTEGER NOT NULL DEFAULT 60, level_channel_id INTEGER,
                        level_message TEXT NOT NULL DEFAULT 'level',
                        announce_enabled INTEGER NOT NULL DEFAULT 1,
                        rank_title TEXT NOT NULL DEFAULT 'title',
                        rank_message TEXT NOT NULL DEFAULT 'message',
                        rank_footer TEXT NOT NULL DEFAULT 'footer',
                        rank_banner_url TEXT
                    )
                """)
                await db.execute("INSERT INTO cutie_level_config(guild_id) VALUES(123)")
                await db.commit()
            await leveling.init_db()
            cfg = await leveling.get_config(123)
            self.assertEqual(cfg["leaderboard_title"], "🏆 Level Leaderboard")
            self.assertEqual(cfg["leaderboard_description"], "Top members by total XP")
            self.assertEqual(cfg["leaderboard_footer"], "LOVE • Level & Ranked")
            self.assertIsNone(cfg["leaderboard_banner_url"])
        asyncio.run(run())



    def test_level_rewards_use_role_picker_and_allow_adding_more(self):
        source = Path(leveling.__file__).read_text(encoding="utf-8")
        self.assertIn("class RewardRoleSelect(discord.ui.RoleSelect)", source)
        self.assertIn('label="Add Another Role"', source)
        self.assertIn("view=RewardRolePicker(self.guild_id, level)", source)
        self.assertNotIn('role_id = discord.ui.TextInput(label="Role ID', source)

    def test_leaderboard_studio_mounts_channel_picker_and_test_post(self):
        source = Path(leveling.__file__).read_text(encoding="utf-8")
        studio = source[source.index("class LeaderboardStudio"):source.index("async def leaderboard_embed")]
        self.assertIn("self.add_item(LeaderboardChannelSelect(guild_id))", studio)
        self.assertIn('label="Post Test"', studio)
        self.assertIn("weekly_leaderboard_channel_id", studio)
        self.assertIn("channel.send(embed=await leaderboard_embed", studio)

    def test_weekly_leaderboard_due_handles_host_restart_after_9am(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        ist = ZoneInfo("Asia/Kolkata")
        sunday_before = datetime(2026, 12, 20, 8, 59, tzinfo=ist)
        sunday_after = datetime(2026, 12, 20, 10, 15, tzinfo=ist)
        monday = datetime(2026, 12, 21, 10, 15, tzinfo=ist)
        today = sunday_after.date().isoformat()

        self.assertFalse(leveling.weekly_leaderboard_due(sunday_before, None))
        self.assertTrue(leveling.weekly_leaderboard_due(sunday_after, None))
        self.assertFalse(leveling.weekly_leaderboard_due(sunday_after, today))
        self.assertFalse(leveling.weekly_leaderboard_due(monday, None))

    def test_leaderboard_studio_upload_channel_and_weekly_schedule(self):
        source = Path(leveling.__file__).read_text(encoding="utf-8")
        self.assertIn("class LeaderboardBannerUploadModal", source)
        self.assertIn('label="Upload Banner"', source)
        self.assertIn("class LeaderboardChannelSelect", source)
        self.assertIn("weekly_leaderboard_channel_id=channel.id", source)
        self.assertIn("weekly_leaderboard_enabled=1", source)
        self.assertIn("async def weekly_leaderboard_scheduler(bot)", source)
        self.assertIn("ZoneInfo", source)
        self.assertIn("Asia/Kolkata", source)
        self.assertIn("now.weekday() == 6 and now.hour >= 9", source)
        self.assertIn("weekly_leaderboard_last_post", source)
        self.assertIn("leveling.weekly_leaderboard_scheduler(self)", Path(__file__).parents[1].joinpath("bot.py").read_text(encoding="utf-8"))

    def test_ranked_card_has_direct_file_upload_not_url_field(self):
        source = Path(leveling.__file__).read_text(encoding="utf-8")
        self.assertIn("class RankedBannerUploadModal", source)
        self.assertIn("discord.ui.FileUpload", source)
        self.assertIn('label="Upload Banner"', source)
        card_modal = source[source.index("class RankedCardModal"):source.index("class XPSettingsModal")]
        self.assertNotIn("Banner image URL", card_modal)


    def test_level_message_modal_labels_respect_discord_45_character_limit(self):
        source = Path(leveling.__file__).read_text(encoding="utf-8")
        modal = source[source.index("class LevelMessageModal"):source.index("class RankedCardModal")]
        import re
        labels = re.findall(r'label\s*=\s*"([^"]*)"', modal)
        self.assertTrue(labels)
        self.assertTrue(all(1 <= len(label) <= 45 for label in labels), labels)

    def test_level_up_announcement_combines_growth_and_rank_in_one_embed(self):
        class FakeAvatar:
            url = "https://example.com/avatar.png"
        class FakeMember:
            display_name = "CHHAVA"
            display_avatar = FakeAvatar()
        cfg = {"rank_footer": "LOVE • Level & Ranked", "rank_banner_url": None}
        embed = leveling.level_up_announcement_embed(
            FakeMember(), 1, "Bronze", 123, "🎉 CHHAVA reached Level 1!", cfg
        )
        self.assertEqual(embed.title, "🎉 CHHAVA reached Level 1!")
        self.assertEqual(len(embed.fields), 2)
        self.assertEqual(embed.fields[0].name, "📊 Level Growth")
        self.assertIn("23 / 254 XP", embed.fields[0].value)
        self.assertEqual(embed.fields[1].name, "🏆 Ranked Tier")
        self.assertIn("Bronze", embed.fields[1].value)

    def test_level_announcement_and_studio_test_include_real_member_ping(self):
        source = Path(leveling.__file__).read_text(encoding="utf-8")
        self.assertIn("content=message.author.mention", source)
        self.assertIn("embed=announcement", source)
        self.assertIn('label="Test Level-Up"', source)
        self.assertIn("content=i.user.mention", source)
        self.assertIn("embed=announcement", source)
        self.assertIn("level_up_announcement_embed(i.user", source)
        self.assertIn("AllowedMentions(users=[i.user], roles=False, everyone=False)", source)


    def test_weekly_leaderboard_channel_and_scheduler_settings_persist(self):
        async def run():
            await leveling.save_config(
                777,
                weekly_leaderboard_channel_id=987654321,
                weekly_leaderboard_enabled=1,
                weekly_leaderboard_last_post="2026-12-20",
            )
            cfg = await leveling.get_config(777)
            self.assertEqual(cfg["weekly_leaderboard_channel_id"], 987654321)
            self.assertEqual(cfg["weekly_leaderboard_enabled"], 1)
            self.assertEqual(cfg["weekly_leaderboard_last_post"], "2026-12-20")
        asyncio.run(run())

    def test_all_level_and_ranked_saved_upload_actions_use_animation(self):
        source = Path(leveling.__file__).read_text(encoding="utf-8")
        for marker in ("Level-Up Channel Saved!", "Level Reward Saved!", "Level Reward Removed!",
                       "Leaderboard Design Saved!", "Leaderboard Banner Saved!", "Ranked Card Banner Saved!"):
            with self.subTest(marker=marker):
                self.assertIn(marker, source)
        self.assertIn("await animate_interaction_success", source)

    def test_leaderboard_success_actions_use_animated_success_helper(self):
        source = Path(leveling.__file__).read_text(encoding="utf-8")
        studio = source[source.index("class LeaderboardChannelSelect"):source.index("async def leaderboard_embed")]
        self.assertIn("await send_success(i, \"Leaderboard Channel Saved\"", studio)
        self.assertIn("await send_success(i, \"Leaderboard Test Posted\"", studio)
        self.assertIn("await send_success(i, \"Weekly Leaderboard Updated\"", studio)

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
