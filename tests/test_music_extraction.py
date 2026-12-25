import unittest

import music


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
