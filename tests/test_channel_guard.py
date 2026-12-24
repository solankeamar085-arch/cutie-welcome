from types import SimpleNamespace

from channel_guard import (
    valid_count_message,
    valid_invite_message,
    valid_media_message,
)


def test_invite_channel_accepts_discord_invite_only():
    assert valid_invite_message("https://discord.gg/example-code")
    assert valid_invite_message("discord.com/invite/example-code")


def test_invite_channel_rejects_text_and_non_discord_links():
    assert not valid_invite_message("Join my server https://discord.gg/example-code")
    assert not valid_invite_message("https://example.com")
    assert not valid_invite_message("hello everyone")


def test_media_channel_accepts_image_or_video_attachment_only():
    image = SimpleNamespace(content_type="image/png")
    video = SimpleNamespace(content_type="video/mp4")
    assert valid_media_message("", [image])
    assert valid_media_message("", [video])
    assert valid_media_message("", [image, video])


def test_media_channel_rejects_text_caption_and_other_file_types():
    image = SimpleNamespace(content_type="image/png")
    archive = SimpleNamespace(content_type="application/zip")
    assert not valid_media_message("my picture", [image])
    assert not valid_media_message("", [archive])
    assert not valid_media_message("plain text", [])


def test_counting_requires_next_integer_and_different_user():
    assert valid_count_message("1", 0, 1, None, 101)
    assert valid_count_message("2", 0, 2, 101, 202)
    assert not valid_count_message("3", 0, 2, 101, 202)
    assert not valid_count_message("2", 0, 2, 202, 202)
    assert not valid_count_message("2.0", 0, 2, 101, 202)
    assert not valid_count_message("2", 1, 2, 101, 202)
