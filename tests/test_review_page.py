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


def _rendered(h):
    """The page without <script> and <style>: what the server renders as text (not the embedded catalogs)."""
    return re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", h, flags=re.S)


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
        shown = _rendered(h)  # not the embedded catalogs: those hold every text anyway
        self.assertIn(">Will be added automatically</small>", shown)
        self.assertIn(">Exact matches</span>", shown)
        self.assertIn(f'class="spotify-load" data-sid="{SID}"', h)  # player only on click (429 at ~600 at once)
        self.assertIn(f'href="https://open.spotify.com/track/{SID}"', h)
        self.assertNotIn("<iframe", h)
        self.assertIn('src="/audio/2.mp3"', h)
        self.assertIn("Paste a Spotify link", h)
        self.assertIn("prefers-color-scheme:dark", h)
        self.assertNotIn("Reason <script>", h)  # escaped, in the text and in the params attribute
        self.assertNotIn("<script>alert", h)
        self.assertIn("T &lt;b&gt;", h)
        self.assertIn('href="https://open.spotify.com/search/x"', h)
        self.assertIn('<html lang="en">', h)
        self.assertRegex(h, r'<article class="card" data-id="2" data-candidate="' + SID + '"[^>]*>')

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

    def test_footer_leads_to_the_start_page_and_names_the_command(self):
        h = page.build_page([])
        footer = h[h.index('<footer class="end">'):h.index("</footer>")]
        self.assertRegex(footer, r"When you&#x27;re done, continue on the start page\.</span> <span[^>]*>You&#x27;ll see the "
                                 r"list there first, and the tool only adds the songs when you click the button under the "
                                 r"list\.</span>")
        # grey: the blue button under a card is that card's Add
        self.assertRegex(footer, r'<a class="btn btn-skip go-add" href="/#add"><span[^>]*>Add your songs</span></a>')
        code = html.escape(i18n.COMMAND)
        self.assertRegex(footer, r"Or in the terminal:</span> <code>" + re.escape(code) + r" add</code>")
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
        shown = _rendered(h)
        self.assertIn(">Werden automatisch hinzugefügt</small>", shown)
        self.assertIn(">Exakte Treffer</span>", shown)
        self.assertIn(">Weglassen</button>", shown)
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
        self.assertEqual(_card_ids(h, 'data-view="queue"', 'data-view="done"'),
                         ["b", "d", "e", "a", "c", "f", "g"])
        for heading in ("Very likely the same", "Uploaded by the artist", "Same title, version unclear",
                        "TikTok recognizes the song, version unclear", "Probably another version", "No suggestion",
                        "Spotify song already in the playlist"):
            self.assertIn(heading, _rendered(h))
        # 7 cards, one is already done
        self.assertRegex(h, r'<b id="decided">0</b> of 6 decided')

    def test_same_suggestion_stands_together_with_a_note(self):
        K1, K2 = "1" * 22, "2" * 22
        classification = [
            {"music_id": "p1", "category": "check", "reason": reason(), "tiktok": _tt(), "candidate": _c(K1)},
            {"music_id": "p2", "category": "check", "reason": reason(), "tiktok": _tt(), "candidate": _c(K2)},
            {"music_id": "p3", "category": "check", "reason": reason(), "tiktok": _tt(), "candidate": _c(K1)},
        ]
        h = page.build_page(classification)
        self.assertEqual(_card_ids(h, 'data-view="queue"', 'data-view="done"'), ["p1", "p3", "p2"])
        self.assertEqual(h.count("The same Spotify suggestion appears for 2 sounds"), 2)

    def test_exact_already_added_without_not_this_one(self):
        classification = [{"music_id": "1", "category": "exact", "reason": reason(), "tiktok": _tt("Song", "B", False), "candidate": _c(SID)}]
        h = page.build_page(classification, added={SID})
        self.assertIn(">In your playlist</small>", _rendered(h))
        self.assertIn("In the playlist", h)
        self.assertRegex(h, r'<details class="group"><summary[^>]*>Show all 1</summary>')  # collapsed, decisions first
        self.assertNotIn('data-action="skip" data-i18n="page.btn_not_this"', h)
        h2 = page.build_page(classification)
        self.assertIn(">Will be added automatically</small>", _rendered(h2))
        self.assertIn('data-action="skip" data-i18n="page.btn_not_this">Leave out', h2)

    def test_without_song_info_with_title_first(self):
        classification = [
            {"music_id": "u1", "category": "unknown", "reason": reason("upload_no_song"), "tiktok": _tt("original sound - abc"), "candidate": None},
            {"music_id": "u2", "category": "unknown", "reason": reason("upload_no_song"), "tiktok": _tt("оригинальный звук"), "candidate": None},
            {"music_id": "u3", "category": "unknown", "reason": reason("upload_no_song"), "tiktok": _tt("Rainy bus stop"), "candidate": None},
        ]
        h = page.build_page(classification)
        self.assertEqual(_card_ids(h, 'data-view="nosong"', 'data-view="unavailable"'), ["u3", "u1", "u2"])


class OneAtATimeStructureTest(unittest.TestCase):
    """Design B (2026-12-07): the page holds every sound; the client shows one "Your call" sound at a time and the
    other sections as lists. Here the server side: views, order, positions, empty states. Behaviour in the browser:
    tests/node/review_flow.test.mjs."""

    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)

    def test_cards_carry_group_and_position_in_group_order(self):
        K = {c: c * 22 for c in "ABC"}
        classification = [
            {"music_id": "r1", "category": "check", "reason": reason("upload_mapped"), "tiktok": _tt(), "candidate": _c(K["A"])},
            {"music_id": "s1", "category": "check", "reason": reason(), "tiktok": _tt("Song", "b", False), "candidate": _c(K["B"]),
             "comparison": {"title_equal": True}},
            {"music_id": "r2", "category": "check", "reason": reason("upload_mapped"), "tiktok": _tt(), "candidate": _c(K["C"])},
        ]
        h = page.build_page(classification)
        found = re.findall(r'<article class="card" data-id="([^"]+)" data-candidate="[^"]*" data-group="([^"]+)" data-pos="(\d+)"', h)
        self.assertEqual(found, [("s1", "same", "1"), ("r1", "recognized", "1"), ("r2", "recognized", "2")])
        # a group with no sounds is not offered in the sidebar
        links = re.findall(r'data-group-link="([^"]+)"', h)
        self.assertEqual(links, ["same", "recognized"])
        # the four counts are the section links
        self.assertEqual(re.findall(r'<a class="tile" href="#([a-z]+)"', h), ["exact", "queue", "nosong", "unavailable"])

    def test_lists_stay_lists_and_the_done_state_names_the_next_step(self):
        classification = [
            {"music_id": "1", "category": "exact", "reason": reason(), "tiktok": _tt("Song", "B", False), "candidate": _c(SID)},
            {"music_id": "2", "category": "check", "reason": reason("upload_mapped"), "tiktok": _tt(), "candidate": _c("Q" * 22)},
            {"music_id": "3", "category": "unknown", "reason": reason("upload_no_song"), "tiktok": _tt(), "candidate": None},
            {"music_id": "4", "category": "unavailable", "reason": reason("tiktok_missing"), "tiktok": None, "candidate": None},
        ]
        h = page.build_page(classification)
        views = re.findall(r'<section class="view[^"]*" data-view="([a-z]+)"', h)
        self.assertEqual(views, ["exact", "queue", "done", "nosong", "unavailable"])
        exact = h[h.index('data-view="exact"'):h.index('data-view="queue"')]
        self.assertIn('<div class="row" data-id="1">', exact)
        self.assertNotIn("<article", exact)
        done = h[h.index('data-view="done"'):h.index('data-view="nosong"')]
        self.assertIn("That was the last sound with a suggestion.", done)
        self.assertIn("Now add the songs on the start page.</span>", done)
        self.assertIn('<a class="btn btn-add go-add" href="/#add"><span data-i18n="web.review_add">Add your songs</span></a>', done)
        self.assertIn(f"Or in the terminal:</span> <code>{html.escape(i18n.COMMAND)} add</code>", done)
        nosong = h[h.index('data-view="nosong"'):h.index('data-view="unavailable"')]
        self.assertIn('<div class="list nosong"><article class="card" data-id="3" data-candidate="">', nosong)
        self.assertIn('data-action="skip"', nosong)
        self.assertIn('data-action="paste"', nosong)

    def test_an_empty_classification_still_renders_every_view(self):
        h = page.build_page([])
        for view in ("exact", "queue", "done", "nosong", "unavailable"):
            self.assertIn(f'data-view="{view}"', h)
        self.assertNotIn('data-group-link="', h)
        self.assertIn('<b id="decided">0</b>', h)
        self.assertGreaterEqual(h.count('data-i18n="page.none"'), 4)

    def test_the_counts_add_up(self):
        """To decide (without the ones already in the playlist) + No song info = the total of the progress bar."""
        S = {c: c * 22 for c in "ABC"}
        classification = [
            {"music_id": "1", "category": "exact", "reason": reason(), "tiktok": _tt("Song", "B", False), "candidate": _c(S["A"])},
            {"music_id": "2", "category": "exact", "reason": reason(), "tiktok": _tt("Song", "B", False), "candidate": _c(S["C"])},
            {"music_id": "3", "category": "check", "reason": reason("upload_mapped"), "tiktok": _tt(), "candidate": _c(S["B"])},
            {"music_id": "4", "category": "check", "reason": reason("upload_mapped"), "tiktok": _tt(), "candidate": _c(S["A"])},
            {"music_id": "5", "category": "unknown", "reason": reason("upload_no_song"), "tiktok": _tt(), "candidate": None},
        ]
        h = _rendered(page.build_page(classification, added={S["A"]}))
        tiles = dict(re.findall(r'<a class="tile" href="#([a-z]+)"[^>]*><b>(\d+)</b>', h))
        self.assertEqual(tiles, {"exact": "2", "queue": "1", "nosong": "1", "unavailable": "0"})
        self.assertRegex(h, r'<b id="decided">0</b> of 2 decided')
        self.assertRegex(h, r'<span data-i18n="page\.decide_title">To decide</span><span>1</span>')
        # one name for the exact list, whether or not all of it is in the playlist yet
        self.assertRegex(h, r'<a class="tile" href="#exact"[^>]*><b>2</b><span data-i18n="page\.exact_title">Exact matches</span>')

    def test_eyebrows_are_rendered_text(self):
        h = _rendered(page.build_page([{"music_id": "1", "category": "exact", "reason": reason(),
                                        "tiktok": _tt("Song", "B", False), "candidate": _c(SID)}]))
        self.assertIn(">Will be added automatically</small>", h)
        self.assertIn(">Exact matches</span>", h)

    def test_sounds_already_in_the_playlist_get_no_add_or_skip(self):
        classification = [{"music_id": "7", "category": "check", "reason": reason("upload_mapped"), "tiktok": _tt(), "candidate": _c(SID)}]
        h = page.build_page(classification, added={SID})
        card = h[h.index('<article class="card" data-id="7"'):h.index("</article>", h.index('data-id="7"'))]
        self.assertIn('data-group="in_playlist"', card)
        self.assertNotIn('data-action="add"', card)
        self.assertNotIn('data-action="skip"', card)
        self.assertIn('data-i18n="page.exact_in_playlist"', card)
        self.assertIn("data-other", card)

    def test_links_only_https_and_long_group_names_can_wrap(self):
        classification = [{"music_id": "5", "category": "check", "reason": reason("official_no_mapping"),
                           "tiktok": _tt("T", "x", False), "candidate": None, "search_url": "javascript:alert(1)"}]
        h = page.build_page(classification)
        self.assertNotIn("javascript:", h)
        self.assertNotIn("text-overflow:ellipsis", page.CSS)  # names wrap instead of being cut off (phone picker)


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
            self.assertTrue(all(k.startswith(("page.", "reason.", "web.review_")) for k in embedded[lang]))  # web.review_: the way back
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
