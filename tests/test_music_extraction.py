import unittest
from unittest import mock

import music


class SoundCloudFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_skips_drm_exact_match_and_uses_next_playable_result(self):
        class FakeYDL:
            def __init__(self, options):
                self.options = options

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def extract_info(self, url, download=False):
                if url.startswith("ytsearch5:"):
                    raise music.yt_dlp.utils.DownloadError("Sign in to confirm you're not a bot")
                if url.startswith("scsearch10:"):
                    return {"entries": [
                        {"title": "Ranjha Official Audio", "webpage_url": "https://soundcloud.com/demo/ranjha-drm"},
                        {"title": "Ranjha Acoustic", "webpage_url": "https://soundcloud.com/demo/ranjha-playable"},
                    ]}
                if url.endswith("ranjha-drm"):
                    raise music.yt_dlp.utils.DownloadError("This video is DRM protected")
                return {
                    "title": "Ranjha Acoustic",
                    "webpage_url": url,
                    "url": "https://stream.example/audio",
                    "thumbnail": None,
                    "duration": 180,
                }

        with mock.patch.object(music.yt_dlp, "YoutubeDL", FakeYDL):
            track = await music._extract("Ranjha", 1234)

        self.assertIsNotNone(track)
        self.assertEqual(track.title, "Ranjha Acoustic")
        self.assertEqual(track.source_name, "SoundCloud")
        self.assertEqual(track.stream_url, "https://stream.example/audio")


class MusicExtractionErrorClassificationTests(unittest.TestCase):
    def test_youtube_bot_verification_message(self):
        error = RuntimeError("Sign in to confirm you're not a bot")
        self.assertEqual(music._classify_extraction_error(error), "youtube_verification")

    def test_login_required_code_is_classified(self):
        error = RuntimeError("playability status: LOGIN_REQUIRED")
        self.assertEqual(music._classify_extraction_error(error), "youtube_verification")

    def test_private_video_is_classified(self):
        error = RuntimeError("This is a private video")
        self.assertEqual(music._classify_extraction_error(error), "unavailable")

    def test_age_restricted_video_is_classified(self):
        error = RuntimeError("This video is age-restricted")
        self.assertEqual(music._classify_extraction_error(error), "restricted")

    def test_unknown_error_falls_back_to_generic(self):
        error = RuntimeError("unexpected extractor failure")
        self.assertEqual(music._classify_extraction_error(error), "extract_failed")

    def test_soundcloud_backup_keeps_exact_title_match(self):
        self.assertTrue(music._query_match("Ranjha", "Ranjha - Official Audio"))

    def test_soundcloud_backup_rejects_unrelated_title(self):
        self.assertFalse(music._query_match("Ranjha", "Random Trending Song"))


if __name__ == "__main__":
    unittest.main()
