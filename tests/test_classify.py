import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tiktok_to_spotify import classify as cl
from tiktok_to_spotify import i18n
from tiktok_to_spotify.paths import read_json

HERE = Path(__file__).resolve().parent
CACHE = HERE / "fixtures" / "cache"


def spotify(title, artists, sid="A" * 22):
    return {sid: {"id": sid, "title": title, "artists": artists, "album": "Alb", "year": 2020, "cover": None, "duration_s": 100}}


def tiktok(title, author, original=False, ids=("A" * 22,)):
    return {"id": "1", "title": title, "authorName": author, "original": original, "spotify_ids": list(ids), "duration": 30}


def classify(t, sp):
    return cl.classify_one({"music_id": "1", "link": "x", "date": "d"}, t, sp)


def reason_text(entry, lang="en"):
    r = entry["reason"]
    return i18n.t(f"reason.{r['code']}", lang=lang, **r["params"])


class LanguageTestCase(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)


class RealCasesTest(LanguageTestCase):
    """The 7 synthetic sounds in tests/fixtures/cache, built to reproduce the edge cases of real exports."""

    @classmethod
    def setUpClass(cls):
        cls.spo = {p.stem: read_json(p) for p in (CACHE / "spotify").glob("*.json")}

    def classify_sound(self, mid):
        return cl.classify_one({"music_id": mid}, read_json(CACHE / "tiktok" / f"{mid}.json"), self.spo)

    def test_official_sound_with_feat_and_two_authors_is_exact(self):
        e = self.classify_sound("7000000000000000101")
        self.assertEqual(e["category"], "exact", reason_text(e))
        self.assertEqual(e["reason"], {"code": "exact_match", "params": {}})
        self.assertEqual(e["comparison"]["title_tiktok_normalized"], e["comparison"]["title_spotify_normalized"])
        self.assertEqual(e["comparison"]["shared_artists"], ["kenji arlo", "mira voss"])
        self.assertEqual(e["candidate"]["spotify_id"], "4fKq9ZtW2xLmB7RcYh1NdE")

    def test_user_uploads_with_mapping_are_check(self):
        for mid in ("7000000000000000102", "7000000000000000103", "7000000000000000104"):
            e = self.classify_sound(mid)
            self.assertEqual(e["category"], "check", mid)
            self.assertEqual(e["reason"]["code"], "upload_mapped")
            self.assertIn("Uploaded by a TikTok user", reason_text(e))
            self.assertTrue(e["candidate"]["spotify_id"])

    def test_user_uploads_without_mapping_are_unknown(self):
        for mid in ("7000000000000000105", "7000000000000000106", "7000000000000000107"):
            e = self.classify_sound(mid)
            self.assertEqual(e["category"], "unknown", mid)
            self.assertEqual(e["reason"]["code"], "upload_no_song")
            self.assertIsNone(e["candidate"])
            self.assertTrue(e["search_url"].startswith("https://open.spotify.com/search/"))

    def test_generic_titles_are_dropped_from_the_search(self):
        self.assertEqual(self.classify_sound("7000000000000000105")["search_url"], "https://open.spotify.com/search/quietfern")
        self.assertEqual(self.classify_sound("7000000000000000106")["search_url"], "https://open.spotify.com/search/bruno.mp3")
        self.assertEqual(self.classify_sound("7000000000000000107")["search_url"],
                         "https://open.spotify.com/search/rafa_vlogs%20rafa_vlogs")


class TitleTest(unittest.TestCase):
    def equal(self, a, b):
        return cl.normalize_title(a) == cl.normalize_title(b) != ""

    def test_sped_up_against_plain(self):
        self.assertFalse(self.equal("Song", "Song - Sped Up"))
        self.assertFalse(self.equal("Song (Slowed + Reverb)", "Song"))

    def test_bracket_and_dash_spelling_equal(self):
        self.assertTrue(self.equal("Song (Sped Up)", "Song - Sped Up"))

    def test_remixer_a_against_b(self):
        self.assertFalse(self.equal("Song (A Remix)", "Song (B Remix)"))
        self.assertTrue(self.equal("Song (A Remix)", "song - a remix"))

    def test_remaster_against_plain(self):
        self.assertFalse(self.equal("Song - 2011 Remaster", "Song"))
        self.assertFalse(self.equal("Song", "Song (Radio Edit)"))
        self.assertFalse(self.equal("Song (Extended Mix)", "Song"))

    def test_feat_difference_is_equal(self):
        self.assertTrue(self.equal("Don't Stop (feat. Mira)", "Don't Stop"))
        self.assertTrue(self.equal("Song [ft. X]", "Song"))
        self.assertTrue(self.equal("Song feat. X", "Song"))
        self.assertTrue(self.equal("Song (with X)", "Song"))
        self.assertTrue(self.equal("Song ft. X - Sped Up", "Song - Sped Up"))

    def test_feat_bracket_with_version_stays(self):
        self.assertFalse(self.equal("Song (with You Remix)", "Song"))

    def test_curly_apostrophe(self):
        self.assertTrue(self.equal("Don’t Stop", "Don't Stop"))
        self.assertTrue(self.equal("Don‘t", "Don't"))

    def test_unicode_and_case(self):
        self.assertTrue(self.equal("ＳＯＮＧ", "song"))

    def test_empty_title_is_never_equal(self):
        self.assertFalse(self.equal("\U0001F3B5", "\U0001F3B5"))


class ArtistTest(unittest.TestCase):
    def test_separators(self):
        self.assertEqual(cl.split_artists("Mira & Kenji"), ["mira", "kenji"])
        self.assertEqual(cl.split_artists("A x B × C und D and E/F"), ["a", "b", "c", "d", "e", "f"])
        self.assertEqual(cl.split_artists("A feat. B ft. C"), ["a", "b", "c"])
        self.assertEqual(cl.split_artists(["Kenji Arlo", "Mira"]), ["kenji arlo", "mira"])

    def test_overlap(self):
        self.assertEqual(cl.shared_artists("Mira & Kenji Arlo", ["Kenji Arlo", "Mira"]), ["kenji arlo", "mira"])
        self.assertEqual(cl.shared_artists("Alex", ["Bert"]), [])

    def test_letter_x_inside_a_name_is_not_split(self):
        self.assertEqual(cl.split_artists("Alex Max"), ["alex max"])


class CategoryTest(LanguageTestCase):
    def test_exact(self):
        self.assertEqual(classify(tiktok("Song (feat. Z)", "A & B"), spotify("Song", ["B", "C"]))["category"], "exact")

    def test_title_difference_is_check(self):
        e = classify(tiktok("Song", "A"), spotify("Song - Sped Up", ["A"]))
        self.assertEqual(e["category"], "check")
        self.assertEqual(e["reason"], {"code": "official_title_differs",
                                       "params": {"tiktok_title": "Song", "spotify_title": "Song - Sped Up"}})
        self.assertIn("titles differ", reason_text(e))

    def test_artist_does_not_match(self):
        e = classify(tiktok("Song", "Alex"), spotify("Song", ["Bert"]))
        self.assertEqual(e["category"], "check")
        self.assertEqual(e["reason"], {"code": "official_artist_differs",
                                       "params": {"tiktok_artist": "Alex", "spotify_artists": "Bert"}})
        self.assertIn("no artist in common", reason_text(e))

    def test_title_and_artist_differ_gives_all_four_params(self):
        e = classify(tiktok("Song", "Alex"), spotify("Other", ["Bert", "Cleo"]))
        self.assertEqual(e["reason"]["code"], "official_both_differ")
        self.assertEqual(e["reason"]["params"], {"tiktok_title": "Song", "spotify_title": "Other",
                                                 "tiktok_artist": "Alex", "spotify_artists": "Bert, Cleo"})

    def test_official_without_spotify_id_is_check_with_search_url(self):
        e = classify(tiktok("My Song", "The Band", ids=()), {})
        self.assertEqual(e["category"], "check")
        self.assertEqual(e["reason"]["code"], "official_no_mapping")
        self.assertIsNone(e["candidate"])
        self.assertEqual(e["search_url"], "https://open.spotify.com/search/my%20song%20The%20Band")

    def test_upload_with_id_is_never_exact_even_with_equal_title(self):
        self.assertEqual(classify(tiktok("Song", "A", original=True), spotify("Song", ["A"]))["category"], "check")

    def test_upload_without_id_is_unknown(self):
        self.assertEqual(classify(tiktok("original sound", "x", original=True, ids=()), {})["category"], "unknown")

    def test_missing_tiktok_metadata_is_unavailable(self):
        for t in (None, {"id": "1", "error": "no_music_data"}, {}):
            self.assertEqual(classify(t, {})["category"], "unavailable")

    def test_reason_code_tells_failed_lookup_from_not_fetched(self):
        self.assertEqual(classify({"id": "1", "error": "no_music_data"}, {})["reason"], {"code": "tiktok_missing", "params": {}})
        self.assertEqual(classify(None, {})["reason"], {"code": "not_fetched", "params": {}})

    def test_missing_original_field_is_unavailable(self):
        t = tiktok("Song", "A")
        t["original"] = None
        e = classify(t, spotify("Song", ["A"]))
        self.assertEqual(e["category"], "unavailable")
        self.assertEqual(e["reason"]["code"], "no_original_flag")

    def test_missing_spotify_data_is_never_exact(self):
        e = classify(tiktok("Song", "A"), {})
        self.assertEqual(e["category"], "check")
        self.assertEqual(e["reason"]["code"], "spotify_data_missing")
        self.assertIn("could not be loaded", reason_text(e))
        self.assertEqual(e["candidate"]["spotify_id"], "A" * 22)
        self.assertFalse(e["candidate"]["has_data"])


class ReasonTextTest(unittest.TestCase):
    def test_every_code_has_text_in_both_languages(self):
        codes = ["tiktok_missing", "not_fetched", "no_original_flag", "upload_no_song", "upload_mapped",
                 "official_no_mapping", "spotify_data_missing", "exact_match", "official_title_differs",
                 "official_artist_differs", "official_both_differ"]
        params = {"tiktok_title": "T", "spotify_title": "S", "tiktok_artist": "A", "spotify_artists": "B"}
        for code in codes:
            for lang in ("en", "de"):
                text = i18n.t(f"reason.{code}", lang=lang, **params)
                self.assertNotEqual(text, f"reason.{code}", (code, lang))
                self.assertNotIn("{", text, (code, lang))

    def test_german_reason_text(self):
        e = classify(tiktok("Song", "A"), spotify("Song - Sped Up", ["A"]))
        self.assertEqual(reason_text(e, "de"),
                         "Offizieller TikTok-Sound, aber Titel verschieden (TikTok „Song“, Spotify „Song - Sped Up“).")


class MainTest(LanguageTestCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"TTS_DATA_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def run_main(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cl.main(["x"])
        return code, out.getvalue(), err.getvalue()

    def test_missing_favorites_file_exits_1(self):
        code, out, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("favorites.json is missing", err)
        self.assertFalse((self.data / "classification.json").exists())

    def test_writes_classification_and_prints_summary(self):
        (self.data / "tiktok").mkdir()
        (self.data / "spotify").mkdir()
        for p in (CACHE / "tiktok").glob("*.json"):
            (self.data / "tiktok" / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
        for p in (CACHE / "spotify").glob("*.json"):
            (self.data / "spotify" / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
        favorites = [{"music_id": p.stem, "link": "x", "date": "d"} for p in sorted((CACHE / "tiktok").glob("*.json"))]
        favorites.append({"music_id": "7000000000000000999", "link": "x", "date": "d"})  # never fetched
        (self.data / "favorites.json").write_text(json.dumps(favorites), encoding="utf-8")
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("Exact matches: 1 · your call: 3 · no song info: 3 · unavailable: 1 (total 8)", out)
        result = read_json(self.data / "classification.json")
        self.assertEqual(result[-1]["reason"]["code"], "not_fetched")
        i18n.set_language("de")
        code, out, _ = self.run_main()
        self.assertIn("Exakte Treffer: 1 · du entscheidest: 3 · ohne Songangabe: 3 · nicht ladbar: 1 (gesamt 8)", out)


if __name__ == "__main__":
    unittest.main()
