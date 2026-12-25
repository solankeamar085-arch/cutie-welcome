import unittest

from youtube_notifications import fetch_latest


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


if __name__ == "__main__":
    unittest.main()
