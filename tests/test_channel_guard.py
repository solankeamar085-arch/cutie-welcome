import unittest
from types import SimpleNamespace

from channel_guard import (
    valid_count_message,
    moderator_bypass_allowed,
    valid_invite_message,
    valid_media_message,
)


class ChannelGuardValidationTests(unittest.TestCase):
    def test_invite_channel_accepts_discord_invite_only(self):
        self.assertTrue(valid_invite_message("https://discord.gg/example-code"))
        self.assertTrue(valid_invite_message("discord.com/invite/example-code"))

    def test_invite_channel_rejects_text_and_non_discord_links(self):
        self.assertFalse(valid_invite_message("Join my server https://discord.gg/example-code"))
        self.assertFalse(valid_invite_message("https://example.com"))
        self.assertFalse(valid_invite_message("hello everyone"))

    def test_media_channel_accepts_image_or_video_attachment_only(self):
        image = SimpleNamespace(content_type="image/png")
        video = SimpleNamespace(content_type="video/mp4")
        self.assertTrue(valid_media_message("", [image]))
        self.assertTrue(valid_media_message("", [video]))
        self.assertTrue(valid_media_message("", [image, video]))

    def test_media_channel_rejects_text_caption_and_other_file_types(self):
        image = SimpleNamespace(content_type="image/png")
        archive = SimpleNamespace(content_type="application/zip")
        self.assertFalse(valid_media_message("my picture", [image]))
        self.assertFalse(valid_media_message("", [archive]))
        self.assertFalse(valid_media_message("plain text", []))

    def test_moderators_cannot_bypass_counting_validation(self):
        self.assertFalse(moderator_bypass_allowed("count", True, False))
        self.assertFalse(moderator_bypass_allowed("count", False, True))
        self.assertFalse(moderator_bypass_allowed("count", True, True))

    def test_moderator_bypass_remains_for_link_and_media_channels(self):
        self.assertTrue(moderator_bypass_allowed("link", True, False))
        self.assertTrue(moderator_bypass_allowed("media", False, True))
        self.assertFalse(moderator_bypass_allowed("link", False, False))

    def test_accepted_count_notice_uses_staged_success_animation(self):
        from pathlib import Path
        import channel_guard
        source = Path(channel_guard.__file__).read_text(encoding="utf-8")
        self.assertIn("Count Accepted!", source)
        self.assertIn("animate_prefix_success", source)

    def test_counting_requires_next_integer_and_different_user(self):
        self.assertTrue(valid_count_message("1", 0, 1, None, 101))
        self.assertTrue(valid_count_message("2", 0, 2, 101, 202))
        self.assertFalse(valid_count_message("3", 0, 2, 101, 202))
        self.assertFalse(valid_count_message("2", 0, 2, 202, 202))
        self.assertFalse(valid_count_message("2.0", 0, 2, 101, 202))
        self.assertFalse(valid_count_message("٢", 0, 2, 101, 202))
        self.assertFalse(valid_count_message("²", 0, 2, 101, 202))
        self.assertFalse(valid_count_message("2", 1, 2, 101, 202))


if __name__ == "__main__":
    unittest.main()
