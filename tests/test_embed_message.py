import tempfile
import unittest
from pathlib import Path

import discord
import embed_message


class EmbedMessageTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        embed_message.DB = Path(self.temp_dir.name) / "cutie-test.sqlite3"
        embed_message.EMBED_DIR = Path(self.temp_dir.name) / "banners"
        embed_message.init_db()
        embed_message.config(123)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_config_isolated_per_guild(self):
        embed_message.save(123, title="Guild A", color=0x123456)
        embed_message.save(456, title="Guild B", color=0xABCDEF)
        self.assertEqual(embed_message.config(123)["title"], "Guild A")
        self.assertEqual(embed_message.config(456)["title"], "Guild B")

    def test_embed_title_description_color_and_footer(self):
        embed_message.save(123, title="Rules", description="Read carefully", color=0x123456, footer="Community")
        e = embed_message.make_embed(embed_message.config(123))
        self.assertEqual(e.title, "Rules")
        self.assertEqual(e.description, "Read carefully")
        self.assertEqual(e.color.value, 0x123456)
        self.assertEqual(e.footer.text, "Community")

    def test_fields_parse_and_ignore_malformed_rows(self):
        embed_message.save(123, fields="Rules | Read this | no\nTeam | Play together | yes\nmalformed")
        e = embed_message.make_embed(embed_message.config(123))
        self.assertEqual(len(e.fields), 2)
        self.assertFalse(e.fields[0].inline)
        self.assertTrue(e.fields[1].inline)

    def test_image_signature_validation(self):
        self.assertTrue(embed_message.valid_image(b"\x89PNG\r\n\x1a\ncontent", ".png"))
        self.assertTrue(embed_message.valid_image(b"\xff\xd8\xffcontent", ".jpg"))
        self.assertTrue(embed_message.valid_image(b"GIF89acontent", ".gif"))
        self.assertTrue(embed_message.valid_image(b"RIFFxxxxWEBPcontent", ".webp"))
        self.assertFalse(embed_message.valid_image(b"GIF89a fake", ".png"))
        self.assertFalse(embed_message.valid_image(b"MZ", ".exe"))

    def test_persistent_yes_no_view_has_stable_custom_ids(self):
        view = embed_message.EmbedResponseView()
        self.assertIsNone(view.timeout)
        ids = {item.custom_id for item in view.children}
        self.assertEqual(ids, {"cutie:embed:yes", "cutie:embed:no"})

    def test_embed_publish_and_uploaded_banner_confirmations_are_animated(self):
        source = Path(embed_message.__file__).read_text(encoding="utf-8")
        self.assertIn("Embed Published!", source)
        self.assertIn("Embed Banner Saved!", source)
        self.assertIn("await animate_interaction_success", source)

    def test_studio_has_preview_publish_and_edit_controls(self):
        view = embed_message.EmbedStudioView(123)
        labels = {item.label for item in view.children if hasattr(item, "label")}
        self.assertTrue({"Edit Content + Color", "Edit Fields", "Banner Upload Help", "Preview",
                         "Clear Banner", "Publish Embed", "Response Role Setup", "Refresh Panel"}.issubset(labels))


if __name__ == "__main__":
    unittest.main()
