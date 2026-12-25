import unittest

from youtube_notifications import entries_after_baseline, fetch_entries, fetch_latest, normalize_creator_input


ATOM = "http://www.w3.org/2005/Atom"
YT = "http://www.youtube.com/xml/schemas/2015"


class FakeResponse:
    status = 200

    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def text(self):
        return self.body


class FakeSession:
    def __init__(self, body):
        self.body = body
        self.url = None

    def get(self, url, timeout=None):
        self.url = url
        return FakeResponse(self.body)



class CreatorInputTests(unittest.TestCase):
    def test_handle_forms(self):
        expected = ("https://www.youtube.com/@ffiesports", "@ffiesports")
        for value in ("ffiesports", "@ffiesports"):
            with self.subTest(value=value):
                self.assertEqual(normalize_creator_input(value), expected)

    def test_share_url_query_is_removed(self):
        self.assertEqual(
            normalize_creator_input("https://youtube.com/@ffiesports?si=shareToken"),
            ("https://www.youtube.com/@ffiesports", "@ffiesports"),
        )

    def test_channel_id_url(self):
        self.assertEqual(
            normalize_creator_input("https://www.youtube.com/channel/UCabc_123?feature=shared"),
            ("https://www.youtube.com/channel/UCabc_123", "UCabc_123"),
        )

    def test_legacy_and_custom_channel_urls(self):
        self.assertEqual(
            normalize_creator_input("https://youtube.com/user/CreatorName"),
            ("https://www.youtube.com/user/CreatorName", "CreatorName"),
        )
        self.assertEqual(
            normalize_creator_input("https://youtube.com/c/CreatorName"),
            ("https://www.youtube.com/c/CreatorName", "CreatorName"),
        )

    def test_rejects_malformed_profile_paths(self):
        for value in (
            "https://youtube.com/@",
            "https://youtube.com/channel/UCabc/extra",
            "https://youtube.com/@creator/video",
            "https://youtube.com/@bad handle",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_creator_input(value)

    def test_rejects_video_playlist_and_wrong_host(self):
        for value in (
            "https://youtube.com/watch?v=abc",
            "https://youtube.com/playlist?list=abc",
            "https://example.com/@ffiesports",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_creator_input(value)

class YouTubeFeedTests(unittest.IsolatedAsyncioTestCase):
    async def test_category_playlist_ids(self):
        channel_id = "UCabcdefghijklmnopqrstuvwxyz123456"
        xml = f"""<feed xmlns="{ATOM}" xmlns:yt="{YT}">
          <entry><yt:videoId>abc123</yt:videoId><title>Sample upload</title>
          <link href="https://www.youtube.com/watch?v=abc123" /></entry>
        </feed>"""
        expected = {
            "video": "UULF",
            "shorts": "UUSH",
            "live": "UULV",
        }
        for feed_type, prefix in expected.items():
            with self.subTest(feed_type=feed_type):
                session = FakeSession(xml)
                result = await fetch_latest(session, channel_id, feed_type)
                self.assertEqual(
                    session.url,
                    "https://www.youtube.com/feeds/videos.xml?playlist_id="
                    + prefix + channel_id[2:],
                )
                self.assertEqual(result["id"], "abc123")
                self.assertEqual(result["title"], "Sample upload")
                self.assertEqual(result["url"], "https://www.youtube.com/watch?v=abc123")

    async def test_empty_feed_returns_none(self):
        session = FakeSession(f'<feed xmlns="{ATOM}" xmlns:yt="{YT}"></feed>')
        self.assertIsNone(await fetch_latest(session, "UCabc", "video"))

    async def test_unknown_feed_type_rejected(self):
        with self.assertRaises(ValueError):
            await fetch_latest(FakeSession(""), "UCabc", "music")



    async def test_feed_returns_multiple_entries_newest_first(self):
        xml = f"""<feed xmlns="{ATOM}" xmlns:yt="{YT}">
          <entry><yt:videoId>new2</yt:videoId><title>Newest</title><link href="https://youtu.be/new2" /></entry>
          <entry><yt:videoId>new1</yt:videoId><title>Newer</title><link href="https://youtu.be/new1" /></entry>
          <entry><yt:videoId>old</yt:videoId><title>Baseline</title><link href="https://youtu.be/old" /></entry>
        </feed>"""
        entries = await fetch_entries(FakeSession(xml), "UCabc", "video")
        self.assertEqual([item["id"] for item in entries], ["new2", "new1", "old"])
        self.assertEqual([item["id"] for item in entries_after_baseline(entries, "old")], ["new1", "new2"])

    def test_baseline_missing_from_feed_requests_safe_rebaseline(self):
        entries = [{"id": "newest"}, {"id": "older"}]
        self.assertIsNone(entries_after_baseline(entries, "expired"))

    def test_baseline_at_latest_returns_no_new_entries(self):
        entries = [{"id": "latest"}, {"id": "older"}]
        self.assertEqual(entries_after_baseline(entries, "latest"), [])

if __name__ == "__main__":
    unittest.main()
