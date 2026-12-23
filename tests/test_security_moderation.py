import asyncio, tempfile, unittest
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
    def test_list_filters_and_limit(self):
        asyncio.run(moderation.create_case(1,2,3,"warn","a"))
        asyncio.run(moderation.create_case(1,5,3,"note","b"))
        self.assertEqual(len(asyncio.run(moderation.list_cases(1,target_id=2))),1)
        with self.assertRaises(ValueError): asyncio.run(moderation.list_cases(1,limit=100))
if __name__=="__main__": unittest.main()
