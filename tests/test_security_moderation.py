import asyncio, tempfile, unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
import security_moderation as moderation

class ModerationCaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp= tempfile.TemporaryDirectory()
        self.patch=patch.object(moderation,"DB_PATH",Path(self.tmp.name)/"cases.sqlite3")
        self.patch.start(); asyncio.run(moderation.init_moderation_db())
    def tearDown(self):
        self.patch.stop(); self.tmp.cleanup()
    def test_create_and_fetch_case(self):
        cid=asyncio.run(moderation.create_case(1,2,3,"warn","  Please follow rules  "))
        case=asyncio.run(moderation.get_case(1,cid))
        self.assertEqual(case["reason"],"Please follow rules")
        self.assertEqual(case["status"],"open")
    def test_guild_scoping(self):
        cid=asyncio.run(moderation.create_case(1,2,3,"note","Context"))
        self.assertIsNone(asyncio.run(moderation.get_case(99,cid)))
        self.assertEqual(asyncio.run(moderation.list_cases(99)),[])
    def test_resolve_is_one_way(self):
        cid=asyncio.run(moderation.create_case(1,2,3,"warn","Test"))
        self.assertTrue(asyncio.run(moderation.resolve_case(1,cid,4,"Handled")))
        self.assertFalse(asyncio.run(moderation.resolve_case(1,cid,4,"Again")))
        case=asyncio.run(moderation.get_case(1,cid))
        self.assertEqual(case["status"],"resolved"); self.assertEqual(case["resolved_by"],4)
    def test_reject_invalid_reason_type_and_ids(self):
        with self.assertRaises(ValueError): asyncio.run(moderation.create_case(1,2,3,"warn"," "))
        with self.assertRaises(ValueError): asyncio.run(moderation.create_case(True,2,3,"warn","x"))
        with self.assertRaises(ValueError): asyncio.run(moderation.create_case(1,2,3,"unknown","x"))
    def test_action_validation(self):
        self.assertEqual(moderation.validate_action("warn","  Be respectful  "),"Be respectful")
        self.assertEqual(moderation.validate_action("timeout","Rule break",600),"Rule break")
        with self.assertRaises(ValueError): moderation.validate_action("timeout","x",20)
        with self.assertRaises(ValueError): moderation.validate_action("ban","x",600)
        with self.assertRaises(ValueError): moderation.validate_action("unknown","x")
    def test_warn_case_does_not_require_role_hierarchy(self):
        async def run():
            guild = SimpleNamespace(id=77, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=1, guild_permissions=SimpleNamespace())
            target = SimpleNamespace(id=22, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=33, guild=guild, top_role=2)
            case_id = await moderation.execute_member_action(
                guild, target, moderator, "warn", "Document incident")
            case = await moderation.get_case(77, case_id)
            self.assertEqual(case["case_type"], "warn")
            self.assertEqual(case["target_id"], 22)
        asyncio.run(run())

    def test_punitive_action_requires_role_hierarchy(self):
        async def run():
            guild = SimpleNamespace(id=78, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=1, guild_permissions=SimpleNamespace(kick_members=True))
            target = SimpleNamespace(id=22, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=33, guild=guild, top_role=2)
            with self.assertRaises(PermissionError):
                await moderation.execute_member_action(
                    guild, target, moderator, "kick", "Test kick")
        asyncio.run(run())

    def test_action_applied_but_case_save_failure_is_explicit(self):
        async def run():
            guild = SimpleNamespace(id=79, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20, guild_permissions=SimpleNamespace(kick_members=True))
            target = SimpleNamespace(id=22, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=33, guild=guild, top_role=15)
            target.kicked = False
            async def kick(reason=None):
                target.kicked = True
            target.kick = kick
            async def failed_save(*args, **kwargs):
                raise OSError("simulated SQLite write failure")
            with patch.object(moderation, "create_case", side_effect=failed_save):
                with self.assertRaises(moderation.ActionAppliedCaseLoggingError):
                    await moderation.execute_member_action(
                        guild, target, moderator, "kick", "Test persistence failure")
            self.assertTrue(target.kicked, "Discord action should have happened before DB failure")
        asyncio.run(run())


    def test_discord_action_failure_does_not_create_case(self):
        async def run():
            guild = SimpleNamespace(id=80, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20, guild_permissions=SimpleNamespace(kick_members=True))
            target = SimpleNamespace(id=22, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=33, guild=guild, top_role=15)
            async def failed_kick(reason=None):
                raise RuntimeError("simulated Discord action failure")
            target.kick = failed_kick
            with self.assertRaisesRegex(RuntimeError, "simulated Discord action failure"):
                await moderation.execute_member_action(
                    guild, target, moderator, "kick", "Test Discord failure")
            self.assertEqual(await moderation.list_cases(80), [],
                             "failed Discord action must not be recorded as successful")
        asyncio.run(run())


    def test_self_owner_and_bot_targets_are_blocked(self):
        async def run():
            guild = SimpleNamespace(id=81, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20,
                guild_permissions=SimpleNamespace(kick_members=True))
            moderator = SimpleNamespace(id=33, guild=guild, top_role=15)
            targets = [
                SimpleNamespace(id=33, guild=guild, top_role=10),  # moderator self
                SimpleNamespace(id=1, guild=guild, top_role=10),   # server owner
                SimpleNamespace(id=9, guild=guild, top_role=10),   # bot itself
            ]
            for target in targets:
                with self.subTest(target_id=target.id):
                    with self.assertRaises(ValueError):
                        await moderation.execute_member_action(
                            guild, target, moderator, "kick", "Protection regression test")
            self.assertEqual(await moderation.list_cases(81), [])
        asyncio.run(run())

    def test_list_filters_and_limit(self):
        asyncio.run(moderation.create_case(1,2,3,"warn","a"))
        asyncio.run(moderation.create_case(1,5,3,"note","b"))
        self.assertEqual(len(asyncio.run(moderation.list_cases(1,target_id=2))),1)
        with self.assertRaises(ValueError): asyncio.run(moderation.list_cases(1,limit=100))

    def test_list_cases_true_sql_pagination_and_open_filter(self):
        async def run():
            ids = []
            for target, status, reason in ((10, "open", "first"), (11, "open", "second"),
                                           (12, "resolved", "third"), (13, "open", "fourth")):
                case_id = await moderation.create_case(120, target, 90, "note", reason)
                if status == "resolved":
                    await moderation.resolve_case(120, case_id, 91, "done")
                ids.append(case_id)
            all_cases = await moderation.list_cases(120, limit=2, offset=0)
            next_page = await moderation.list_cases(120, limit=2, offset=2)
            open_page = await moderation.list_cases(120, status="open", limit=2, offset=0)
            self.assertEqual([row["case_id"] for row in all_cases], ids[-1::-1][:2])
            self.assertEqual([row["case_id"] for row in next_page], ids[-1::-1][2:4])
            self.assertTrue(all(row["status"] == "open" for row in open_page))
            self.assertEqual([row["reason"] for row in open_page], ["fourth", "second"])
        asyncio.run(run())

    def test_list_cases_rejects_invalid_offset(self):
        for offset in (-1, True, 1.5, "1", None):
            with self.subTest(offset=offset):
                with self.assertRaises(ValueError):
                    asyncio.run(moderation.list_cases(1, offset=offset))


    def test_bot_missing_kick_permission_blocks_action(self):
        async def run():
            guild = SimpleNamespace(id=82, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20,
                guild_permissions=SimpleNamespace(kick_members=False))
            target = SimpleNamespace(id=22, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=33, guild=guild, top_role=15)
            async def kick(reason=None):
                raise AssertionError("Discord kick must not be called without permission")
            target.kick = kick
            with self.assertRaisesRegex(PermissionError, "Kick Members"):
                await moderation.execute_member_action(
                    guild, target, moderator, "kick", "Missing bot permission test")
            self.assertEqual(await moderation.list_cases(82), [])
        asyncio.run(run())

    def test_bot_role_hierarchy_blocks_action_before_discord_call(self):
        async def run():
            guild = SimpleNamespace(id=83, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=10,
                guild_permissions=SimpleNamespace(kick_members=True))
            target = SimpleNamespace(id=22, guild=guild, top_role=15)
            moderator = SimpleNamespace(id=33, guild=guild, top_role=20)
            async def kick(reason=None):
                raise AssertionError("Discord kick must not be called below target role")
            target.kick = kick
            with self.assertRaisesRegex(PermissionError, "CUTIE's highest role"):
                await moderation.execute_member_action(
                    guild, target, moderator, "kick", "Bot hierarchy regression test")
            self.assertEqual(await moderation.list_cases(83), [])
        asyncio.run(run())

    def test_target_and_moderator_must_belong_to_same_guild(self):
        async def run():
            guild = SimpleNamespace(id=84, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20,
                guild_permissions=SimpleNamespace(kick_members=True))
            target = SimpleNamespace(id=22, guild=SimpleNamespace(id=999), top_role=10)
            moderator = SimpleNamespace(id=33, guild=guild, top_role=15)
            with self.assertRaisesRegex(ValueError, "Target must be a member"):
                await moderation.execute_member_action(
                    guild, target, moderator, "kick", "Membership validation test")
            target.guild = guild
            moderator.guild = SimpleNamespace(id=999)
            with self.assertRaisesRegex(ValueError, "Moderator must be a member"):
                await moderation.execute_member_action(
                    guild, target, moderator, "kick", "Moderator membership test")
            self.assertEqual(await moderation.list_cases(84), [])
        asyncio.run(run())

    def test_case_history_embed_uses_real_line_breaks(self):
        from security import moderation_cases_embed
        embed = moderation_cases_embed([{
            "case_id": 1, "target_id": 2, "moderator_id": 3,
            "case_type": "note", "status": "open", "reason": "Test reason",
        }], page=0)
        field_value = embed.fields[0].value
        self.assertIn("\\nTest reason", field_value)
        self.assertNotIn("\\\\nTest reason", field_value)

    def test_case_list_renderer_limits_reason_preview(self):
        from security import _format_case_list_line
        case = {
            "case_id": 13, "target_id": 789, "case_type": "note",
            "status": "open", "reason": "R" * 500,
        }
        rendered = _format_case_list_line(case)
        self.assertIn("R" * 120, rendered)
        self.assertNotIn("R" * 121, rendered)

    def test_case_list_renderer_escapes_untrusted_markdown_fields(self):
        case = {
            "case_id": 12,
            "target_id": 456,
            "case_type": "warn*_",
            "status": "open~",
            "reason": "abuse **formatting** and @everyone",
        }
        from security import _format_case_list_line
        rendered = _format_case_list_line(case)
        self.assertIn("warn\\*\\_", rendered)
        self.assertIn("open\\~", rendered)
        self.assertIn("abuse \\*\\*formatting\\*\\*", rendered)
        self.assertIn("<@456>", rendered)

    def test_case_create_and_resolve_each_write_audit_events(self):
        async def run():
            case_id = await moderation.create_case(91, 12, 34, "note", "Audit test")
            self.assertTrue(await moderation.resolve_case(91, case_id, 56, "Reviewed"))
            async with __import__('aiosqlite').connect(moderation.DB_PATH) as db:
                cur = await db.execute(
                    "SELECT action, actor_id FROM cutie_moderation_case_audit "
                    "WHERE guild_id=? AND case_id=? ORDER BY id", (91, case_id))
                rows = await cur.fetchall()
            self.assertEqual(rows, [("case_created", 34), ("case_resolved", 56)])
        asyncio.run(run())

    def test_case_audit_details_json_contains_expected_values(self):
        async def run():
            case_id = await moderation.create_case(92, 23, 45, "warn", "Check details")
            async with __import__('aiosqlite').connect(moderation.DB_PATH) as db:
                cur = await db.execute(
                    "SELECT details FROM cutie_moderation_case_audit "
                    "WHERE guild_id=? AND case_id=? AND action='case_created'", (92, case_id))
                details = __import__('json').loads((await cur.fetchone())[0])
            self.assertEqual(details, {"target_id": 23, "case_type": "warn", "reason": "Check details"})
            self.assertTrue(await moderation.resolve_case(92, case_id, 67, "Closed after review"))
            async with __import__('aiosqlite').connect(moderation.DB_PATH) as db:
                cur = await db.execute(
                    "SELECT details FROM cutie_moderation_case_audit "
                    "WHERE guild_id=? AND case_id=? AND action='case_resolved'", (92, case_id))
                details = __import__('json').loads((await cur.fetchone())[0])
            self.assertEqual(details, {"note": "Closed after review"})
        asyncio.run(run())

    def test_case_creation_rolls_back_if_audit_insert_fails(self):
        async def run():
            async with __import__('aiosqlite').connect(moderation.DB_PATH) as db:
                await db.execute("CREATE TRIGGER fail_case_audit BEFORE INSERT ON cutie_moderation_case_audit BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END")
                await db.commit()
            with self.assertRaises(Exception):
                await moderation.create_case(93, 24, 46, "warn", "Atomicity check")
            self.assertEqual(await moderation.list_cases(93), [])
        asyncio.run(run())

    def test_case_resolution_rolls_back_if_audit_insert_fails(self):
        async def run():
            case_id = await moderation.create_case(94, 25, 47, "note", "Atomic resolution check")
            async with __import__('aiosqlite').connect(moderation.DB_PATH) as db:
                await db.execute("CREATE TRIGGER fail_resolve_audit BEFORE INSERT ON cutie_moderation_case_audit WHEN NEW.action='case_resolved' BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END")
                await db.commit()
            with self.assertRaises(Exception):
                await moderation.resolve_case(94, case_id, 68, "Should roll back")
            case = await moderation.get_case(94, case_id)
            self.assertEqual(case["status"], "open")
            self.assertIsNone(case["resolved_by"])
        asyncio.run(run())

    def test_timeout_applies_requested_duration_and_records_case(self):
        async def run():
            guild = SimpleNamespace(id=95, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20,
                guild_permissions=SimpleNamespace(moderate_members=True))
            target = SimpleNamespace(id=26, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=48, guild=guild, top_role=15)
            target.applied_timeout = None
            target.timeout_reason = None
            async def timeout(duration, reason=None):
                target.applied_timeout = duration
                target.timeout_reason = reason
            target.timeout = timeout
            case_id = await moderation.execute_member_action(
                guild, target, moderator, "timeout", "Timeout regression", 600)
            self.assertEqual(target.applied_timeout.total_seconds(), 600)
            self.assertEqual(target.timeout_reason, "Timeout regression")
            case = await moderation.get_case(95, case_id)
            self.assertEqual(case["case_type"], "timeout")
            self.assertEqual(case["target_id"], 26)
            self.assertEqual(case["reason"], "Timeout regression")
        asyncio.run(run())

    def test_ban_case_save_failure_reports_action_was_applied(self):
        async def run():
            guild = SimpleNamespace(id=102, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20,
                guild_permissions=SimpleNamespace(ban_members=True))
            target = SimpleNamespace(id=30, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=52, guild=guild, top_role=15)
            target.banned = False
            async def ban(reason=None, delete_message_seconds=0):
                target.banned = True
            target.ban = ban
            async def failed_save(*args, **kwargs):
                raise OSError("simulated ban case DB failure")
            with patch.object(moderation, "create_case", side_effect=failed_save):
                with self.assertRaises(moderation.ActionAppliedCaseLoggingError):
                    await moderation.execute_member_action(
                        guild, target, moderator, "ban", "Ban case DB failure")
            self.assertTrue(target.banned)
        asyncio.run(run())

    def test_kick_and_ban_api_failures_do_not_create_cases(self):
        async def run():
            for action, permission in (("kick", "kick_members"), ("ban", "ban_members")):
                guild = SimpleNamespace(id=100 if action == "kick" else 101, owner_id=1)
                guild.me = SimpleNamespace(id=9, top_role=20,
                    guild_permissions=SimpleNamespace(kick_members=True, ban_members=True))
                target = SimpleNamespace(id=29, guild=guild, top_role=10)
                moderator = SimpleNamespace(id=51, guild=guild, top_role=15)
                async def failed(reason=None, **kwargs):
                    raise RuntimeError(f"simulated {action} API failure")
                if action == "kick":
                    target.kick = failed
                else:
                    target.ban = failed
                with self.assertRaisesRegex(RuntimeError, f"{action} API failure"):
                    await moderation.execute_member_action(
                        guild, target, moderator, action, f"{action} API failure")
                self.assertEqual(await moderation.list_cases(guild.id), [])
        asyncio.run(run())

    def test_timeout_case_save_failure_reports_action_was_applied(self):
        async def run():
            guild = SimpleNamespace(id=97, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20,
                guild_permissions=SimpleNamespace(moderate_members=True))
            target = SimpleNamespace(id=28, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=50, guild=guild, top_role=15)
            target.timeout_applied = False
            async def timeout(duration, reason=None):
                target.timeout_applied = True
            target.timeout = timeout
            async def failed_save(*args, **kwargs):
                raise OSError("simulated timeout case DB failure")
            with patch.object(moderation, "create_case", side_effect=failed_save):
                with self.assertRaises(moderation.ActionAppliedCaseLoggingError):
                    await moderation.execute_member_action(
                        guild, target, moderator, "timeout", "Case DB failure", 600)
            self.assertTrue(target.timeout_applied)
        asyncio.run(run())

    def test_timeout_discord_failure_does_not_create_case(self):
        async def run():
            guild = SimpleNamespace(id=96, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20,
                guild_permissions=SimpleNamespace(moderate_members=True))
            target = SimpleNamespace(id=27, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=49, guild=guild, top_role=15)
            async def failed_timeout(duration, reason=None):
                raise RuntimeError("simulated timeout API failure")
            target.timeout = failed_timeout
            with self.assertRaisesRegex(RuntimeError, "timeout API failure"):
                await moderation.execute_member_action(
                    guild, target, moderator, "timeout", "Timeout API failure", 600)
            self.assertEqual(await moderation.list_cases(96), [])
        asyncio.run(run())

    def test_missing_timeout_and_ban_permissions_block_before_api_and_case(self):
        async def run():
            for action, permission, api_name in (
                ("timeout", "moderate_members", "timeout"),
                ("ban", "ban_members", "ban"),
            ):
                guild = SimpleNamespace(id=110 if action == "timeout" else 111, owner_id=1)
                guild.me = SimpleNamespace(id=9, top_role=20,
                    guild_permissions=SimpleNamespace(moderate_members=False, ban_members=False))
                target = SimpleNamespace(id=40, guild=guild, top_role=10)
                moderator = SimpleNamespace(id=60, guild=guild, top_role=15)
                async def forbidden_api(*args, **kwargs):
                    raise AssertionError(f"{api_name} API must not be called without permission")
                setattr(target, api_name, forbidden_api)
                with self.subTest(action=action):
                    with self.assertRaises(PermissionError):
                        await moderation.execute_member_action(
                            guild, target, moderator, action, "Missing permission regression",
                            600 if action == "timeout" else None)
                    self.assertEqual(await moderation.list_cases(guild.id), [])
        asyncio.run(run())

    def test_timeout_duration_rejects_bool_and_non_integer_values(self):
        for invalid_duration in (True, False, 600.0, "600", None):
            with self.subTest(duration=invalid_duration):
                with self.assertRaises(ValueError):
                    moderation.validate_action("timeout", "Strict duration validation", invalid_duration)

    def test_case_reason_length_limit_is_enforced_before_discord_action(self):
        async def run():
            guild = SimpleNamespace(id=112, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20,
                guild_permissions=SimpleNamespace(kick_members=True))
            target = SimpleNamespace(id=41, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=61, guild=guild, top_role=15)
            async def should_not_run(reason=None):
                raise AssertionError("Discord action must not run for invalid reason")
            target.kick = should_not_run
            with self.assertRaises(ValueError):
                await moderation.execute_member_action(
                    guild, target, moderator, "kick", "R" * 1001)
            self.assertEqual(await moderation.list_cases(112), [])
        asyncio.run(run())

    def test_warn_is_case_only_and_does_not_require_role_hierarchy(self):
        async def run():
            guild = SimpleNamespace(id=113, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20,
                guild_permissions=SimpleNamespace(kick_members=False, ban_members=False,
                                                 moderate_members=False))
            target = SimpleNamespace(id=42, guild=guild, top_role=20)
            moderator = SimpleNamespace(id=62, guild=guild, top_role=10)
            case_id = await moderation.execute_member_action(
                guild, target, moderator, "warn", "Document incident only")
            case = await moderation.get_case(113, case_id)
            self.assertEqual(case["case_type"], "warn")
            self.assertEqual(case["target_id"], 42)
            self.assertEqual(case["reason"], "Document incident only")
        asyncio.run(run())

    def test_bot_missing_moderate_members_permission_blocks_timeout_before_api(self):
        async def run():
            guild = SimpleNamespace(id=115, owner_id=1)
            guild.me = SimpleNamespace(id=9, top_role=20,
                guild_permissions=SimpleNamespace(moderate_members=False))
            target = SimpleNamespace(id=44, guild=guild, top_role=10)
            moderator = SimpleNamespace(id=63, guild=guild, top_role=15)
            async def forbidden_timeout(duration, reason=None):
                raise AssertionError("timeout API must not run without Moderate Members")
            target.timeout = forbidden_timeout
            with self.assertRaisesRegex(PermissionError, "Moderate Members"):
                await moderation.execute_member_action(
                    guild, target, moderator, "timeout", "Missing timeout permission test", 600)
            self.assertEqual(await moderation.list_cases(115), [])
        asyncio.run(run())

if __name__ == "__main__":
    unittest.main()
