"""The review page: structure, sorting into groups, escaping and the bilingual texts.
Behaviour in a real browser: tests/node/playback.test.mjs and tests/node/language.test.mjs."""
import html
import json
import re
import unittest
from pathlib import Path

from tiktok_to_spotify import i18n
from tiktok_to_spotify import review_page as page

SID = "3hVmXq7RtB1cLw9ZpKe4Ns"  # synthetic: 22 alphanumeric characters
ROOT = Path(__file__).resolve().parent.parent
ALL_REASON_CODES = {
    "tiktok_missing": {}, "not_fetched": {}, "no_original_flag": {}, "upload_no_song": {}, "upload_mapped": {},
    "official_no_mapping": {}, "spotify_data_missing": {}, "exact_match": {},
    "official_title_differs": {"tiktok_title": "Title <b>", "spotify_title": "Other"},
    "official_artist_differs": {"tiktok_artist": "Band A", "spotify_artists": "Band B"},
    "official_both_differ": {"tiktok_title": "T1", "spotify_title": "T2", "tiktok_artist": "A1", "spotify_artists": "A2"},
}


def reason(code="exact_match", **params):
    return {"code": code, "params": params}


def _c(sid, title="Song", artists=("B",)):
    return {"spotify_id": sid, "title": title, "artists": list(artists), "album": None, "year": None, "has_data": True}


def _tt(title="original sound", author="x", original=True):
    return {"title": title, "authorName": author, "original": original, "duration": 20, "audio_file": None, "cover_file": None}


def _card_ids(h, section_start, section_end):
    part = h[h.index(section_start):h.index(section_end)]
    return re.findall(r'<article class="card" data-id="([^"]+)"', part)


class PageTest(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)

    def test_page_from_classification(self):
        cand = {"spotify_id": SID, "title": "T <b>", "artists": ["A"], "album": "Alb", "year": 2020, "has_data": True}
        tt = {"title": "Title", "authorName": "Author", "duration": 20, "audio_file": "audio/1.mp3", "cover_file": "cover/1.jpg"}
        classification = [
            {"music_id": "1", "category": "exact", "reason": reason(), "tiktok": tt, "candidate": cand},
            {"music_id": "2", "category": "check", "reason": reason("official_title_differs", tiktok_title="Reason <script>", spotify_title="x"),
             "tiktok": tt, "candidate": cand, "search_url": None},
            {"music_id": "3", "category": "unknown", "reason": reason("upload_no_song"), "tiktok": tt, "candidate": None,
             "search_url": "https://open.spotify.com/search/x"},
            {"music_id": "4", "category": "unavailable", "reason": reason("tiktok_missing"), "tiktok": None, "candidate": None},
        ]
        h = page.build_page(classification)
        self.assertIn("Will be added automatically (exact match)", h)
        self.assertIn(f'class="spotify-load" data-sid="{SID}"', h)  # player only on click (429 at ~600 at once)
        self.assertIn(f'href="https://open.spotify.com/track/{SID}"', h)
        self.assertNotIn("<iframe", h)
        self.assertIn('src="/audio/2.mp3"', h)
        self.assertIn("Paste another Spotify link", h)
        self.assertIn("prefers-color-scheme:dark", h)
        self.assertNotIn("Reason <script>", h)  # escaped, in the text and in the params attribute
        self.assertNotIn("<script>alert", h)
        self.assertIn("T &lt;b&gt;", h)
        self.assertIn('href="https://open.spotify.com/search/x"', h)
        self.assertIn('<html lang="en">', h)
        self.assertRegex(h, r'<article class="card" data-id="2" data-candidate="' + SID + '">')

    def test_user_data_never_becomes_markup(self):
        evil = '"><img src=x onerror=alert(1)>'
        classification = [{
            "music_id": "9", "category": "check", "reason": reason("official_title_differs", tiktok_title=evil, spotify_title=evil),
            "tiktok": _tt(evil, evil), "candidate": _c(SID, evil, (evil,))}]
        h = page.build_page(classification)
        self.assertNotIn("<img src=x", h)
        self.assertNotIn(evil, h)
        self.assertIn(html.escape(evil), h)
        # the params attribute is valid JSON once unescaped and still holds the original text
        params = re.search(r'class="reason" data-i18n="reason\.official_title_differs" data-i18n-params="([^"]*)"', h)
        self.assertEqual(json.loads(html.unescape(params.group(1)))["tiktok_title"], evil)

    def test_footer_names_the_command(self):
        h = page.build_page([])
        code = html.escape(i18n.COMMAND)
        self.assertRegex(h, r"When you&#x27;re done, run</span> <code>" + re.escape(code) + r" add</code> "
                            r"<span[^>]*>in the terminal\. It shows the list first and asks before it adds anything\.</span>")
        self.assertNotIn("--apply", h)
        self.assertNotIn("not built yet", h)

    def test_embedded_texts_name_the_command_of_this_platform(self):
        h = page.build_page([])
        catalogs = json.loads(re.search(r'<script type="application/json" id="i18n">(.*?)</script>', h).group(1))
        self.assertNotIn("{command}", json.dumps(catalogs, ensure_ascii=False))
        self.assertIn(i18n.COMMAND, catalogs["en"]["page.banner_server_down"])
        self.assertIn(i18n.COMMAND, catalogs["de"]["page.banner_server_down"])

    def test_page_in_german_server_side(self):
        h = page.build_page([{"music_id": "1", "category": "exact", "reason": reason(), "tiktok": _tt("Song", "B", False),
                              "candidate": _c(SID)}], lang="de")
        self.assertIn('<html lang="de">', h)
        self.assertIn("Wird automatisch hinzugefügt (exakter Treffer)", h)
        self.assertIn("Doch nicht", h)
        self.assertIn('data-lang="de" aria-pressed="true"', h)

    def test_language_switch_and_hooks(self):
        h = page.build_page([])
        self.assertRegex(h, r'<div class="lang-switch" data-lang-switch[^>]*><button type="button" data-lang="en" aria-pressed="true">EN</button>'
                            r'<button type="button" data-lang="de" aria-pressed="false">DE</button></div>')
        for hook in ('id="volume"', 'id="volume-value"', 'id="decided"', 'id="banner"', "'tts_lang'", "'tts_volume'"):
            self.assertIn(hook, h)
        self.assertIn('<script type="application/json" id="i18n">', h)


class SortingTest(unittest.TestCase):
    """Real run 2026-12-06: 625 cards. The probably identical ones go to the top, finished ones to the bottom."""

    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)

    def test_review_list_sorted_by_groups(self):
        S = {c: c * 22 for c in "ABCDEFG"}
        classification = [
            {"music_id": "a", "category": "check", "reason": reason(), "tiktok": _tt(), "candidate": _c(S["A"])},
            {"music_id": "c", "category": "check", "reason": reason(), "tiktok": _tt("Song slowed", "y"), "candidate": _c(S["C"])},
            {"music_id": "f", "category": "check", "reason": reason(), "tiktok": _tt("Title", "y", False), "candidate": None,
             "search_url": "https://open.spotify.com/search/x"},
            {"music_id": "g", "category": "check", "reason": reason(), "tiktok": _tt(), "candidate": _c(S["G"])},
            {"music_id": "e", "category": "check", "reason": reason(), "tiktok": _tt("Song2", "y"), "candidate": _c(S["E"], "Song2")},
            {"music_id": "d", "category": "check", "reason": reason(), "tiktok": _tt("original sound", "B"), "candidate": _c(S["D"])},
            {"music_id": "b", "category": "check", "reason": reason(), "tiktok": _tt("Song", "b-artist", False), "candidate": _c(S["B"]),
             "comparison": {"title_equal": True, "shared_artists": False}},
        ]
        h = page.build_page(classification, added={S["G"]})
        self.assertEqual(_card_ids(h, 'data-i18n="page.decide_title"', 'data-i18n="page.no_song_title"'),
                         ["b", "d", "e", "a", "c", "f", "g"])
        for heading in ("Very likely the same", "Uploaded by the artist", "Same title, version open",
                        "TikTok recognizes the song, version open", "Probably another version", "No suggestion",
                        "Spotify song already in the playlist"):
            self.assertIn(heading, h)
        # 7 cards, one is already done
        self.assertRegex(h, r'<b id="decided">0</b> <span data-i18n="page.chip_of"[^>]*>of 6</span>')

    def test_same_suggestion_stands_together_with_a_note(self):
        K1, K2 = "1" * 22, "2" * 22
        classification = [
            {"music_id": "p1", "category": "check", "reason": reason(), "tiktok": _tt(), "candidate": _c(K1)},
            {"music_id": "p2", "category": "check", "reason": reason(), "tiktok": _tt(), "candidate": _c(K2)},
            {"music_id": "p3", "category": "check", "reason": reason(), "tiktok": _tt(), "candidate": _c(K1)},
        ]
        h = page.build_page(classification)
        self.assertEqual(_card_ids(h, 'data-i18n="page.decide_title"', 'data-i18n="page.no_song_title"'), ["p1", "p3", "p2"])
        self.assertEqual(h.count("The same Spotify suggestion appears for 2 sounds"), 2)

    def test_exact_already_added_without_not_this_one(self):
        classification = [{"music_id": "1", "category": "exact", "reason": reason(), "tiktok": _tt("Song", "B", False), "candidate": _c(SID)}]
        h = page.build_page(classification, added={SID})
        self.assertIn("Added to Spotify (exact match)", h)
        self.assertIn("In the playlist", h)
        self.assertRegex(h, r'<details class="group"><summary[^>]*>Show all 1</summary>')  # collapsed, decisions first
        self.assertNotIn('data-action="skip" data-i18n="page.btn_not_this"', h)
        h2 = page.build_page(classification)
        self.assertIn("Will be added automatically (exact match)", h2)
        self.assertIn('data-action="skip" data-i18n="page.btn_not_this">Not this one', h2)

    def test_without_song_info_with_title_first(self):
        classification = [
            {"music_id": "u1", "category": "unknown", "reason": reason("upload_no_song"), "tiktok": _tt("original sound - abc"), "candidate": None},
            {"music_id": "u2", "category": "unknown", "reason": reason("upload_no_song"), "tiktok": _tt("оригинальный звук"), "candidate": None},
            {"music_id": "u3", "category": "unknown", "reason": reason("upload_no_song"), "tiktok": _tt("Rainy bus stop"), "candidate": None},
        ]
        h = page.build_page(classification)
        self.assertEqual(_card_ids(h, 'data-i18n="page.no_song_title"', 'data-i18n="page.unavailable_title"'), ["u3", "u1", "u2"])


class CatalogKeysTest(unittest.TestCase):
    """Every text key the page uses exists in both languages; the embedded catalogs are what the client reads."""

    @classmethod
    def setUpClass(cls):
        S = {c: c * 22 for c in "ABCDEFG"}
        classification = [
            {"music_id": "1", "category": "exact", "reason": reason(), "tiktok": _tt("Song", "B", False), "candidate": _c(S["A"])},
            {"music_id": "2", "category": "exact", "reason": reason(), "tiktok": _tt("Song", "B", False), "candidate": _c(S["B"], None)},
            {"music_id": "3", "category": "check", "reason": reason("official_both_differ", **ALL_REASON_CODES["official_both_differ"]),
             "tiktok": {"title": None, "authorName": "x", "original": False, "audio_file": "a", "cover_file": "c"}, "candidate": _c(S["C"], None)},
            {"music_id": "4", "category": "check", "reason": reason("upload_mapped"), "tiktok": _tt("Song slowed"), "candidate": _c(S["D"])},
            {"music_id": "5", "category": "check", "reason": reason("official_no_mapping"), "tiktok": _tt("T", "x", False), "candidate": None,
             "search_url": "https://open.spotify.com/search/x"},
            {"music_id": "6", "category": "check", "reason": reason("upload_mapped"), "tiktok": _tt(), "candidate": _c(S["E"])},
            {"music_id": "7", "category": "check", "reason": reason("upload_mapped"), "tiktok": _tt(), "candidate": _c(S["F"])},
            {"music_id": "8", "category": "check", "reason": reason("upload_mapped"), "tiktok": _tt(), "candidate": _c(S["F"])},
            {"music_id": "9", "category": "unknown", "reason": reason("upload_no_song"), "tiktok": _tt(), "candidate": None},
        ]
        for n, (code, params) in enumerate(ALL_REASON_CODES.items()):
            classification.append({"music_id": f"2{n:02d}", "category": "unavailable", "reason": reason(code, **params),
                                   "tiktok": None, "candidate": None})
        cls.html = page.build_page(classification, added={S["B"], S["G"]})
        cls.catalogs = {lang: i18n.catalog(lang) for lang in i18n.LANGUAGES}

    def test_every_data_i18n_key_exists_in_both_catalogs(self):
        keys = set(re.findall(r'data-i18n="([^"]+)"', self.html))
        for attr in re.findall(r'data-i18n-attr="([^"]+)"', self.html):
            keys |= {pair.split(":", 1)[1] for pair in attr.split(";")}
        self.assertGreater(len(keys), 40)
        for code in ALL_REASON_CODES:
            self.assertIn("reason." + code, keys)
        for lang in i18n.LANGUAGES:
            self.assertEqual(sorted(k for k in keys if k not in self.catalogs[lang]), [], f"missing in {lang}")

    def test_keys_the_client_code_uses_exist_in_both_catalogs(self):
        keys = set(re.findall(r"'(page\.[a-z_]+)'", page.JS))
        self.assertIn("page.status_will_add", keys)
        self.assertIn("page.spotify_hint", keys)
        self.assertIn("page.banner_server_down", keys)
        for lang in i18n.LANGUAGES:
            self.assertEqual(sorted(k for k in keys if k not in self.catalogs[lang]), [], f"missing in {lang}")

    def test_params_attribute_is_valid_json_and_matches_the_placeholders(self):
        found = re.findall(r'data-i18n="([^"]+)" data-i18n-params="([^"]*)"', self.html)
        self.assertTrue(found)
        for key, raw in found:
            params = json.loads(html.unescape(raw))
            for lang in i18n.LANGUAGES:
                value = self.catalogs[lang][key]
                texts = value.values() if isinstance(value, dict) else [value]
                for text in texts:
                    for name in re.findall(r"\{(\w+)\}", text):
                        self.assertIn(name, params, f"{lang}:{key} needs {name}")

    def test_embedded_catalogs_hold_page_and_reason_texts_for_both_languages(self):
        blob = re.search(r'<script type="application/json" id="i18n">(.*?)</script>', self.html, re.S).group(1)
        self.assertNotIn("<", blob)
        embedded = json.loads(blob)
        self.assertEqual(sorted(embedded), ["de", "en"])
        for lang in ("en", "de"):
            self.assertTrue(all(k.startswith(("page.", "reason.")) for k in embedded[lang]))
            self.assertFalse([k for k in embedded[lang] if k.startswith("page.cli_")])
            self.assertEqual(embedded[lang]["page.title"], self.catalogs[lang]["page.title"])
            self.assertIn("reason.exact_match", embedded[lang])
        self.assertEqual(embedded["de"]["page.title"], "TikTok-Sounds auf Spotify")

    def test_german_catalog_differs_from_english_for_every_page_text(self):
        same = [k for k, v in self.catalogs["en"].items()
                if k.startswith("page.") and v == self.catalogs["de"][k]]
        # names and commands may stay the same in both languages
        self.assertLessEqual(set(same), {"page.spotify_frame_title", "page.paste_placeholder"})


class MainTest(unittest.TestCase):
    def test_main_writes_the_page_into_the_data_dir_and_reports_a_missing_classification(self):
        import contextlib
        import io
        import os
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TTS_DATA_DIR": tmp, "TTS_LANG": "en"}):
            i18n.set_language("en")
            self.addCleanup(i18n.set_language, None)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(page.main([]), 1)
            self.assertIn("classification.json is missing", err.getvalue())
            Path(tmp, "classification.json").write_text("[]", encoding="utf-8")
            Path(tmp, "added.json").write_text(json.dumps({SID: {"time": "x", "music_id": "1"}}), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(page.main([]), 0)
            self.assertTrue(Path(tmp, "review.html").is_file())
            self.assertIn("Page written:", out.getvalue())
            i18n.set_language("de")
            Path(tmp, "classification.json").unlink()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(page.main([]), 1)
            self.assertIn("classification.json fehlt", err.getvalue())


if __name__ == "__main__":
    unittest.main()
