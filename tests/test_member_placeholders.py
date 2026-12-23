import unittest
from types import SimpleNamespace
import discord
from welcome import format_message
from leveling import format_card

class PlaceholderMentionTests(unittest.TestCase):
    def setUp(self):
        self.guild=SimpleNamespace(name="Test Server",member_count=12,created_at=None)
        self.member=SimpleNamespace(mention="<@123456789>",id=123456789,name="mira_user",display_name="Mira",guild=self.guild,joined_at=None,created_at=None)
    def test_welcome_and_goodbye_tags_render_name_not_raw_id(self):
        result=format_message("{user}|{mention}|{member}|{username}|{display_name}|{member_id}",self.member)
        self.assertEqual(result,"Mira|Mira|Mira|mira\\\\_user|Mira|123456789")
        self.assertNotIn("<@123456789>",result)
    def test_level_user_aliases_render_name_not_raw_id(self):
        result=format_card("{user}|{mention}|{member}|{username}|{display_name}|{level}|{rank}|{xp}|{server}",self.member,4,"Silver",250)
        self.assertEqual(result,"Mira|Mira|Mira|mira\\_user|Mira|4|Silver|250|Test Server")
        self.assertNotIn("<@123456789>",result)

if __name__=="__main__": unittest.main()
