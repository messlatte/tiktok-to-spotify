import contextlib
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from tiktok_to_spotify import i18n
from tiktok_to_spotify import spotify_pages as spo

SID = "4fKq9ZtW2xLmB7RcYh1NdE"
SID2 = "0BvTn3JsU8aPyQw6GzXeKo"


class SpotifyParserTest(unittest.TestCase):
    PAGE = ('<html><head><meta property="og:title" content="Don&#039;t Look Back (feat. Mira Voss)"/>'
            '<meta property="og:description" content="Kenji Arlo, Mira Voss · Harbor Lights · Song · 2019"/>'
            '<meta name="music:duration" content="195"/><meta property="og:image" content="https://example.invalid/image/x"/></head></html>')

    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)

    def test_parse(self):
        e = spo.parse_track_page(self.PAGE, SID)
        self.assertEqual((e["title"], e["artists"], e["album"], e["year"], e["duration_s"], e["cover"]),
                         ("Don't Look Back (feat. Mira Voss)", ["Kenji Arlo", "Mira Voss"], "Harbor Lights", 2019, 195,
                          "https://example.invalid/image/x"))

    def test_page_without_og_title_is_an_error(self):
        with self.assertRaises(ValueError) as ctx:
            spo.parse_track_page("<html>Login required</html>", SID)
        self.assertEqual(str(ctx.exception), "no og:title on the page")
        i18n.set_language("de")
        with self.assertRaises(ValueError) as ctx:
            spo.parse_track_page("<html>Login required</html>", SID)
        self.assertEqual(str(ctx.exception), "kein og:title auf der Seite")


class MainTest(unittest.TestCase):
    """main(argv) with the page fetch replaced: no network, no real data folder."""

    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"TTS_DATA_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        pause = mock.patch.object(spo, "PAUSE_SECONDS", 0)
        pause.start()
        self.addCleanup(pause.stop)
        (self.data / "tiktok").mkdir()
        (self.data / "tiktok" / "1.json").write_text(json.dumps({"id": "1", "spotify_ids": [SID, "not-an-id"]}), encoding="utf-8")
        (self.data / "tiktok" / "2.json").write_text(json.dumps({"id": "2", "spotify_ids": [SID2, SID]}), encoding="utf-8")

    def run_main(self, argv, fetch):
        out = io.StringIO()
        with mock.patch.object(spo, "fetch_page", side_effect=fetch), contextlib.redirect_stdout(out):
            code = spo.main(argv)
        return code, out.getvalue()

    def test_collect_ids_keeps_valid_ids_once(self):
        self.assertEqual(spo.collect_ids(self.data), [SID, SID2])

    def test_writes_cache_and_skips_cached_ids(self):
        code, out = self.run_main(["x"], lambda sid: SpotifyParserTest.PAGE)
        self.assertEqual(code, 0)
        self.assertIn("2 Spotify IDs found, 2 without a cache file yet", out)
        self.assertEqual(json.loads((self.data / "spotify" / f"{SID}.json").read_text(encoding="utf-8"))["year"], 2019)
        code, out = self.run_main(["x"], lambda sid: self.fail("cached ids must not be fetched again"))
        self.assertIn("2 Spotify IDs found, 0 without a cache file yet", out)

    def test_refetch_loads_cached_ids_again(self):
        self.run_main(["x"], lambda sid: SpotifyParserTest.PAGE)
        calls = []
        self.run_main(["x", "--refetch"], lambda sid: calls.append(sid) or SpotifyParserTest.PAGE)
        self.assertEqual(calls, [SID, SID2])

    def test_failed_page_saves_nothing_and_warns(self):
        def fetch(sid):
            if sid == SID:
                raise urllib.error.URLError("offline")
            return SpotifyParserTest.PAGE

        code, out = self.run_main(["x"], fetch)
        self.assertEqual(code, 0)
        self.assertFalse((self.data / "spotify" / f"{SID}.json").exists())
        self.assertTrue((self.data / "spotify" / f"{SID2}.json").exists())
        self.assertIn(f"{SID}: NOT loadable", out)
        self.assertIn("Warning: 1 Spotify page could not be loaded; these candidates never count as exact and go to review.", out)

    def test_german_messages(self):
        i18n.set_language("de")
        code, out = self.run_main(["x"], lambda sid: "<html></html>")
        self.assertIn("2 Spotify-IDs gefunden, 2 noch ohne Cache-Datei", out)
        self.assertIn("kein og:title auf der Seite", out)
        self.assertIn("Warnung: 2 Spotify-Seiten nicht ladbar", out)


if __name__ == "__main__":
    unittest.main()
