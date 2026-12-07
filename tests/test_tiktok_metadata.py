"""The TikTok lookup (tiktok_to_spotify/tiktok_metadata.py), without TikTok: a local test server on 127.0.0.1 (ports
19010-19049) and local HTML files. The same cases as tests/node/metadata.test.mjs, plus the browser order and the
German texts. Browser-based tests need Google Chrome, Microsoft Edge or Playwright's Chromium."""
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tiktok_to_spotify import i18n
from tiktok_to_spotify import tiktok_metadata as tm

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIXTURES = HERE / "fixtures"
SPOTIFY_ID = "S" * 22


def ok(id):
    return {"status": "ok", "entry": {"id": id, "title": f"t{id}", "authorName": "a", "original": False,
                                      "spotify_ids": []}}


class Collector:
    def __init__(self):
        self.saved = {}

    def save(self, id, obj):
        self.saved[id] = obj


class LogicBase(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)
        self.c = Collector()


# ---------- Captcha detection on local HTML files (real browser) ----------
class CaptchaDetectionTest(LogicBase):
    def test_fires_on_a_verify_element_not_on_a_normal_page(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = tm.launch_browser(p)
            try:
                page = browser.new_context().new_page()
                page.goto((FIXTURES / "captcha.html").as_uri())
                self.assertIs(tm.captcha_detected(page), True, "id=captcha-verify-container")
                page.goto((FIXTURES / "captcha_class.html").as_uri())
                self.assertIs(tm.captcha_detected(page), True, "class containing captcha")
                page.goto((FIXTURES / "normal_page.html").as_uri())
                self.assertIs(tm.captcha_detected(page), False, "normal page")
            finally:
                browser.close()


# ---------- The main loop ----------
class ProcessAllTest(LogicBase):
    def test_three_empty_pages_in_a_row_stop_with_exit_2_and_are_not_saved(self):
        asked = []
        answers = {"1": "ok", "2": "empty", "3": "empty", "4": "empty", "5": "ok"}

        def fetch(id):
            asked.append(id)
            return ok(id) if answers[id] == "ok" else {"status": "empty", "reason": "x"}

        r = tm.process_all(ids=["1", "2", "3", "4", "5"], fetch=fetch, save=self.c.save)
        self.assertEqual(r.exit_code, tm.EXIT_STOP)
        self.assertEqual(r.stop, "failures")
        self.assertEqual(asked, ["1", "2", "3", "4"], "sound 5 must not be asked any more")
        self.assertEqual(list(self.c.saved), ["1"])
        self.assertEqual(r.pending_failures, ["2", "3", "4"])
        self.assertRegex(tm.stop_message(r), r"STOP: 3 pages in a row")

    def test_two_empty_pages_then_success_saves_both_as_errors_and_resets_the_counter(self):
        sequence = {"1": "empty", "2": "empty", "3": "ok", "4": "empty", "5": "empty"}
        r = tm.process_all(ids=["1", "2", "3", "4", "5"],
                           fetch=lambda id: ok(id) if sequence[id] == "ok" else {"status": "empty"},
                           save=self.c.save)
        self.assertEqual(r.exit_code, 0)
        self.assertIsNone(r.stop)
        self.assertEqual(sorted(self.c.saved), ["1", "2", "3", "4", "5"])
        self.assertEqual(self.c.saved["1"]["error"], "no_music_data")
        self.assertRegex(self.c.saved["1"]["fetched_at"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual(self.c.saved["3"]["title"], "t3")
        self.assertEqual(r.failed, 4)

    def test_accept_missing_infinite_failures_never_stops(self):
        r = tm.process_all(ids=["1", "2", "3", "4"], fetch=lambda id: {"status": "empty"}, save=self.c.save,
                           max_failures=math.inf)
        self.assertEqual(r.exit_code, 0)
        self.assertEqual(len(self.c.saved), 4)

    def test_captcha_in_the_middle_stops_with_exit_2(self):
        asked = []

        def fetch(id):
            asked.append(id)
            return {"status": "captcha"} if id == "2" else ok(id)

        r = tm.process_all(ids=["1", "2", "3"], fetch=fetch, save=self.c.save)
        self.assertEqual(r.exit_code, tm.EXIT_STOP)
        self.assertEqual(r.stop, "captcha")
        self.assertEqual(asked, ["1", "2"])
        self.assertEqual(list(self.c.saved), ["1"])
        self.assertRegex(tm.stop_message(r), r"captcha")

    def test_an_empty_page_before_the_captcha_is_not_saved_as_an_error(self):
        r = tm.process_all(ids=["1", "2"],
                           fetch=lambda id: {"status": "empty"} if id == "1" else {"status": "captcha"},
                           save=self.c.save)
        self.assertEqual(r.exit_code, tm.EXIT_STOP)
        self.assertEqual(self.c.saved, {})

    def test_three_empty_pages_control_sound_returns_data_the_run_goes_on(self):
        # Real case 2026-12-06: 87 of 1,130 sounds deleted, 3 in a row by chance.
        asked, controlled = [], []
        answers = {"1": "ok", "2": "empty", "3": "empty", "4": "empty", "5": "ok"}

        def fetch(id):
            asked.append(id)
            return ok(id) if answers[id] == "ok" else {"status": "empty", "reason": "x"}

        def control(id):
            controlled.append(id)
            return ok(id)

        r = tm.process_all(ids=["1", "2", "3", "4", "5"], fetch=fetch, control=control, save=self.c.save)
        self.assertEqual(r.exit_code, 0)
        self.assertIsNone(r.stop)
        self.assertEqual(controlled, ["1"], "control with the last sound that worked")
        self.assertEqual(asked, ["1", "2", "3", "4", "5"])
        self.assertEqual(sorted(self.c.saved), ["1", "2", "3", "4", "5"])
        self.assertEqual(self.c.saved["3"]["error"], "no_music_data")
        self.assertEqual(r.failed, 3)
        self.assertEqual(r.controls, 1)

    def test_control_sound_empty_too_stops_like_a_block_nothing_saved_as_error(self):
        answers = {"1": "ok", "2": "empty", "3": "empty", "4": "empty", "5": "ok"}
        r = tm.process_all(ids=["1", "2", "3", "4", "5"],
                           fetch=lambda id: ok(id) if answers[id] == "ok" else {"status": "empty", "reason": "x"},
                           control=lambda id: {"status": "empty", "reason": "x"}, save=self.c.save)
        self.assertEqual(r.exit_code, tm.EXIT_STOP)
        self.assertEqual(r.stop, "failures")
        self.assertEqual(r.control_id, "1")
        self.assertEqual(list(self.c.saved), ["1"])
        self.assertRegex(tm.stop_message(r), r"STOP: 3 pages in a row.*the sound 1, which worked before, returns none")

    def test_control_sound_shows_a_captcha_stops_because_of_the_captcha(self):
        r = tm.process_all(ids=["1", "2", "3", "4"],
                           fetch=lambda id: ok(id) if id == "1" else {"status": "empty"},
                           control=lambda id: {"status": "captcha"}, save=self.c.save)
        self.assertEqual(r.stop, "captcha")
        self.assertEqual(r.exit_code, tm.EXIT_STOP)
        self.assertEqual(list(self.c.saved), ["1"])

    def test_without_a_known_sound_there_is_no_control(self):
        controls = []
        r = tm.process_all(ids=["2", "3", "4"], fetch=lambda id: {"status": "empty"},
                           control=lambda id: controls.append(id) or ok("x"), save=self.c.save)
        self.assertEqual(controls, [])
        self.assertEqual(r.stop, "failures")

    def test_start_value_control_id_from_an_earlier_run_is_used_for_the_first_control(self):
        controlled = []

        def control(id):
            controlled.append(id)
            return ok(id)

        r = tm.process_all(ids=["2", "3", "4", "5"],
                           fetch=lambda id: ok(id) if id == "5" else {"status": "empty"},
                           control=control, control_id="99", save=self.c.save)
        self.assertEqual(controlled, ["99"])
        self.assertEqual(r.exit_code, 0)

    def test_the_pause_is_called_between_the_sounds_not_before_the_first(self):
        pauses = []
        tm.process_all(ids=["1", "2", "3"], fetch=ok, save=lambda *a: None, pause=lambda: pauses.append(1))
        self.assertEqual(len(pauses), 2)

    def test_log_lines_use_the_catalog_and_json_style_values(self):
        lines = []
        tm.process_all(ids=["1", "2"], fetch=lambda id: ok(id) if id == "1" else {"status": "captcha"},
                       save=self.c.save, log=lines.append)
        self.assertEqual(lines, ["1: ok - t1 / a (original=false, spotify=-)",
                                 "2: captcha / verification detected -> stopping"])


# ---------- Resuming, ids, entry, retry ----------
class HelpersTest(LogicBase):
    def test_resuming_skips_existing_cache_files_error_entries_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "1.json").write_text("{}")
            (d / "2.json").write_text(json.dumps({"id": "2", "error": "no_music_data"}))
            fav = [{"music_id": "1"}, {"music_id": "2"}, {"music_id": "3"}]
            self.assertEqual(tm.pending_ids(fav, d), ["3"])
            self.assertEqual(tm.pending_ids(fav, d, True), ["1", "2", "3"])

    def test_sound_ids_only_plain_digits_pass(self):
        self.assertEqual([tm.valid_id(i) for i in ("7123456789", "1", "1" * 25)], [True] * 3)
        bad = ["", "1" * 26, "12a", "../12", "12\n", " 12", "12/../../x", "-1", "١٢"]
        self.assertEqual([tm.valid_id(i) for i in bad], [False] * len(bad))
        with tempfile.TemporaryDirectory() as tmp:
            fav = [{"music_id": "../../evil"}, {"music_id": "12\n"}, {"music_id": 7}, {"music_id": None}, {}]
            self.assertEqual(tm.pending_ids(fav, Path(tmp)), ["7"])
        self.assertIsNone(tm.build_entry("9", {"musicInfo": {"music": {"id": "../9", "title": "T"}}}),
                          "an id with a path in TikTok's answer is dropped")
        self.assertIsNone(tm.build_entry("9", {"musicInfo": {"music": {"id": "9\n", "title": "T"}}}))

    def test_timeout_exactly_one_retry(self):
        calls = []

        def seq(*statuses):
            calls.clear()
            it = iter(statuses)

            def once(id):
                calls.append(id)
                return {"status": next(it)}
            return once

        self.assertEqual(tm.fetch_with_retry(seq("timeout", "ok"), "1")["status"], "ok")
        self.assertEqual(len(calls), 2)
        self.assertEqual(tm.fetch_with_retry(seq("timeout", "timeout", "ok"), "1")["status"], "timeout")
        self.assertEqual(len(calls), 2)
        self.assertEqual(tm.fetch_with_retry(seq("empty", "ok"), "1")["status"], "empty")
        self.assertEqual(len(calls), 1)

    def test_build_entry_maps_tt2dsp_to_spotify_and_apple_missing_object_gives_none(self):
        music = {"id": "9", "title": "T", "authorName": "A", "original": True, "duration": 20, "coverMedium": "c",
                 "tt2dsp": {"tt_to_dsp_song_infos": [{"platform": 3, "song_id": SPOTIFY_ID},
                                                     {"platform": 1, "song_id": "42"},
                                                     {"platform": 3, "song_id": ""}]}}
        e = tm.build_entry("9", {"musicInfo": {"music": music}})
        self.assertEqual([e["spotify_ids"], e["apple_ids"], e["original"], e["cover"]],
                         [[SPOTIFY_ID], ["42"], True, "c"])
        self.assertRegex(e["fetched_at"], r"^\d{4}-\d\d-\d\dT")
        self.assertIsNone(tm.build_entry("9", {"statusCode": 10216}))
        self.assertIsNone(tm.build_entry("9", {"musicInfo": {}}))
        self.assertIsNone(tm.build_entry("9", None))
        o = tm.build_entry("9", {"musicInfo": {"music": {"id": "9", "title": "T"}}})
        self.assertIsNone(o["original"], "a missing original field stays null (classify turns it into an error)")
        self.assertEqual(o["spotify_ids"], [])
        self.assertEqual(sorted(o), sorted(["id", "title", "authorName", "album", "original", "is_commerce_music",
                                            "duration", "playUrl", "cover", "spotify_ids", "apple_ids",
                                            "fetched_at"]))

    def test_a_tt2dsp_that_is_not_an_object_counts_as_missing(self):
        """Node's optional chaining gave [] for these; they must not stop the whole run with a traceback."""
        for bad in ("x", ["a"], 5, True, {"tt_to_dsp_song_infos": "x"}, {"tt_to_dsp_song_infos": 5},
                    {"tt_to_dsp_song_infos": None}, {"tt_to_dsp_song_infos": {"platform": 3}}):
            with self.subTest(tt2dsp=bad):
                e = tm.build_entry("9", {"musicInfo": {"music": {"id": "9", "title": "T", "tt2dsp": bad}}})
                self.assertEqual([e["title"], e["spotify_ids"], e["apple_ids"]], ["T", [], []])


# ---------- Media downloads: http and https only ----------
class MediaUrlTest(LogicBase):
    """playUrl and cover come out of TikTok's answer. Only http(s) may be requested: `file:////host/share/x` would
    open an SMB connection on Windows, `file:///dev/zero` never ends on Linux."""

    BAD = ["file:///C:/Users/x/secret.txt", "file:////127.0.0.1/share/x.mp3", "file://host/share/x", "ftp://example.com/x.mp3",
           "data:audio/mpeg;base64,AAAA", "//127.0.0.1/share/x.mp3", "\\\\127.0.0.1\\share\\x.mp3", "/dev/zero", "",
           "FILE:///C:/x", "jar:file:///x.jar!/y"]

    def test_http_get_refuses_every_other_scheme_before_any_request(self):
        with mock.patch.object(tm._OPENER, "open", side_effect=AssertionError("a request was made")) as op:
            for url in self.BAD:
                with self.subTest(url=url), self.assertRaises(ValueError):
                    tm._http_get(url)
            self.assertFalse(op.called)

    def test_a_redirect_to_a_non_http_url_is_refused(self):
        handler = tm._HttpOnlyRedirects()
        req = tm.urllib.request.Request("http://127.0.0.1:1/x")
        for new in ("ftp://example.com/x.mp3", "file:///etc/passwd", "file:////127.0.0.1/share/x"):
            with self.subTest(new=new), self.assertRaises(tm.urllib.error.HTTPError):
                handler.redirect_request(req, None, 302, "Found", {}, new)
        self.assertIsNotNone(handler.redirect_request(req, None, 302, "Found", {}, "https://example.com/y"))

    def test_http_and_https_pass_through_to_the_request(self):
        class Answer:
            status, headers = 200, {"content-type": "audio/mpeg"}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, limit=None):
                return b"abc"[:limit]

        class Headers(dict):
            get = dict.get

        Answer.headers = Headers({"content-type": "audio/mpeg"})
        with mock.patch.object(tm._OPENER, "open", return_value=Answer()) as op:
            for url in ("http://127.0.0.1:1/x.mp3", "HTTPS://example.com/x.mp3"):
                self.assertEqual(tm._http_get(url, limit=2), (200, "audio/mpeg", b"ab"))
            self.assertEqual(op.call_count, 2)

    def test_a_bad_url_in_the_answer_means_no_audio_and_no_cover(self):
        for url in self.BAD:
            context = mock.Mock()
            with self.subTest(url=url), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(tm._OPENER, "open", side_effect=OSError("offline")) as op:
                lookup = tm.Lookup(None, context, tmp, "x", True)
                entry = {"id": "5", "playUrl": url or None, "cover": url or None}
                lookup.fetch_media(entry)
                self.assertFalse(op.called, "a request was made")
                self.assertFalse(context.request.get.called, "the browser context was asked for the URL")
                self.assertIsNone(entry["audio_file"])
                self.assertNotIn("cover_file", entry)
                if url:
                    self.assertIs(entry["audio_check"]["public"], False)
                    self.assertEqual(entry["audio_check"]["status"], None)
                self.assertEqual(list(Path(tmp).iterdir()), [], "nothing written")


# ---------- The browser: Chrome, then Edge, then Playwright's Chromium ----------
class FakePlaywright:
    """Stands in for `playwright.chromium`. A channel in `hang` never starts: like Playwright it gives up after the
    `timeout` it was given (milliseconds); without a limit it hangs for 3 seconds (a real one would hang much longer)."""

    def __init__(self, working, hang=()):
        self.working, self.hang, self.tried, self.timeouts = working, set(hang), [], []
        self.chromium = self

    def launch(self, channel=None, headless=True, args=(), timeout=None):
        self.tried.append((channel, headless, list(args)))
        self.timeouts.append(timeout)
        if channel in self.hang:
            time.sleep(3 if timeout is None else timeout / 1000)
            raise RuntimeError("launch timed out")
        if channel in self.working:
            return "browser"
        raise RuntimeError("no such browser")


class BrowserOrderTest(LogicBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("TTS_BROWSER_CHANNEL", None)

    def test_order_is_chrome_then_edge_then_bundled_and_always_muted_headless(self):
        pw = FakePlaywright(working={None})
        self.assertEqual(tm.launch_browser(pw), "browser")
        self.assertEqual(pw.tried, [("chrome", True, ["--mute-audio"]), ("msedge", True, ["--mute-audio"]),
                                    (None, True, ["--mute-audio"])])

    def test_the_first_one_that_works_wins(self):
        pw = FakePlaywright(working={"chrome", "msedge", None})
        tm.launch_browser(pw)
        self.assertEqual([c for c, _, _ in pw.tried], ["chrome"])
        pw = FakePlaywright(working={"msedge", None})
        tm.launch_browser(pw)
        self.assertEqual([c for c, _, _ in pw.tried], ["chrome", "msedge"])

    def test_bundled_channel_variable_skips_the_installed_browsers(self):
        os.environ["TTS_BROWSER_CHANNEL"] = "bundled"
        pw = FakePlaywright(working={None})
        tm.launch_browser(pw)
        self.assertEqual([c for c, _, _ in pw.tried], [None])

    def test_none_works_gives_one_clear_message_with_the_one_command(self):
        pw = FakePlaywright(working=set())
        with self.assertRaises(tm.BrowserMissing) as cm:
            tm.launch_browser(pw)
        self.assertEqual(len(pw.tried), 3)
        self.assertIn(f"{sys.executable} -m playwright install chromium", str(cm.exception))
        self.assertNotIn("npx", str(cm.exception))
        i18n.set_language("de")
        with self.assertRaises(tm.BrowserMissing) as cm:
            tm.launch_browser(FakePlaywright(working=set()))
        self.assertIn("Kein Browser gefunden", str(cm.exception))
        self.assertIn(f"{sys.executable} -m playwright install chromium", str(cm.exception))

    def test_the_command_names_the_interpreter_that_runs_the_tool_quoted_if_it_has_spaces(self):
        with mock.patch.object(sys, "executable", "/opt/my tools/venv/bin/python"):
            with self.assertRaises(tm.BrowserMissing) as cm:
                tm.launch_browser(FakePlaywright(working=set()))
        self.assertIn('`"/opt/my tools/venv/bin/python" -m playwright install chromium`', str(cm.exception))
        with mock.patch.object(sys, "executable", "/opt/venv/bin/python"):
            with self.assertRaises(tm.BrowserMissing) as cm:
                tm.launch_browser(FakePlaywright(working=set()))
        self.assertIn("`/opt/venv/bin/python -m playwright install chromium`", str(cm.exception))

    def test_every_try_has_a_time_limit_of_30_seconds(self):
        self.assertEqual(tm.LAUNCH_TIMEOUT_MS, 30000)
        pw = FakePlaywright(working=set())
        with self.assertRaises(tm.BrowserMissing):
            tm.launch_browser(pw)
        self.assertEqual(pw.timeouts, [30000, 30000, 30000])

    def test_a_hanging_launch_gives_up_and_the_next_browser_is_tried(self):
        pw = FakePlaywright(working={None}, hang={"chrome", "msedge"})
        started = time.monotonic()
        with mock.patch.object(tm, "LAUNCH_TIMEOUT_MS", 150):
            self.assertEqual(tm.launch_browser(pw), "browser")
        self.assertLess(time.monotonic() - started, 2.5, "the hang was not cut off")
        self.assertEqual([c for c, _, _ in pw.tried], ["chrome", "msedge", None])


class BrokenDriver:
    """sync_playwright() whose driver does not start, as when a virus scanner blocks it."""

    def start(self):
        raise RuntimeError("spawn EPERM: driver blocked")

    __enter__ = start

    def __exit__(self, *args):
        return False


class DriverStartTest(LogicBase):
    """Playwright's own driver does not start: one message with the command that reinstalls Playwright, no traceback."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("playwright.sync_api.sync_playwright", return_value=BrokenDriver())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_message_names_the_reinstall_command_and_the_cause(self):
        with self.assertRaises(tm.BrowserMissing) as cm:
            tm.start_playwright()
        self.assertIn(f"{sys.executable} -m pip install --force-reinstall playwright", str(cm.exception))
        self.assertIn("spawn EPERM", str(cm.exception))
        i18n.set_language("de")
        with self.assertRaises(tm.BrowserMissing) as cm:
            tm.start_playwright()
        self.assertIn("Playwright ist nicht gestartet", str(cm.exception))

    def test_a_run_stops_with_exit_1_and_the_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "favorites.json").write_text(json.dumps([{"music_id": "111", "link": "x", "date": "d"}]), encoding="utf-8")
            err = []
            with mock.patch.dict(os.environ, TTS_DATA_DIR=tmp), \
                    mock.patch.object(sys, "stderr", mock.Mock(write=err.append, flush=lambda: None)):
                code = tm.main([])
        self.assertEqual(code, 1)
        self.assertIn("--force-reinstall playwright", "".join(err))

    def test_check_names_it_instead_of_a_traceback(self):
        from tiktok_to_spotify import cli

        out = []
        self.assertFalse(cli.check_prerequisites(with_browser=True, out=out.append))
        self.assertIn("--force-reinstall playwright", out[-1])


# ---------- End to end against a local test server (no TikTok) ----------
class FakeTikTok:
    """/<mode>/music/x-<id> is the TikTok page, /api/music/detail/ its answer. Modes: ok, captcha, empty, mixed (ids
    starting with 9 are deleted: statusCode 10219, as observed 2026-12-06), block (from the second page on nothing)."""

    def __init__(self):
        outer = self
        self.hits, self.music_pages = [], 0

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, body, ctype, status=200):
                data = body if isinstance(body, bytes) else body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                url = self.path
                outer.hits.append(url)
                m = re.fullmatch(r"/(ok|captcha|empty|mixed|block)/music/x-(\d+)", url)
                if m:
                    mode, id = m.groups()
                    outer.music_pages += 1
                    captcha = '<div id="captcha-verify-container">Verify</div>' if mode == "captcha" else ""
                    deleted = (mode == "mixed" and id.startswith("9")) or (mode == "block" and outer.music_pages > 1)
                    call = "" if mode == "empty" else (
                        f"<script>fetch('/api/music/detail/?musicId={id}{'&gone=1' if deleted else ''}')</script>")
                    return self.send(f"<!doctype html><title>x</title>{captcha}{call}", "text/html; charset=utf-8")
                if re.fullmatch(r"/api/music/detail/\?musicId=\d+&gone=1", url):
                    return self.send(json.dumps({"statusCode": 10219, "statusMsg": ""}), "application/json")
                d = re.fullmatch(r"/api/music/detail/\?musicId=(\d+)", url)
                if d:
                    music = {"id": d.group(1), "title": f"Title {d.group(1)}", "authorName": "Author",
                             "original": False, "duration": 30, "playUrl": f"http://127.0.0.1:{outer.port}/clip.mp3",
                             "tt2dsp": {"tt_to_dsp_song_infos": [{"platform": 3, "song_id": SPOTIFY_ID},
                                                                 {"platform": 1, "song_id": "42"}]}}
                    return self.send(json.dumps({"statusCode": 0, "musicInfo": {"music": music}}), "application/json")
                if url == "/clip.mp3":
                    return self.send(b"ID3-test-audio", "audio/mpeg")
                self.send("no", "text/plain", 404)

        for port in range(19010, 19050):
            try:
                self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
                break
            except OSError:
                continue
        else:
            raise OSError("no free port in 19010-19049")
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def pages(self, needle=""):
        return [u for u in self.hits if "/music/x-" in u and needle in u]


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.server = FakeTikTok()
        self.addCleanup(self.server.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / "data"

    def start(self, mode, ids=None, lang="en", args=(), write_favorites=True):
        self.data.mkdir(exist_ok=True)
        if write_favorites:
            favs = [{"music_id": i, "link": "x", "date": "d"} for i in ids]
            (self.data / "favorites.json").write_text(json.dumps(favs), encoding="utf-8")
        env = dict(os.environ, TTS_DATA_DIR=str(self.data), TTS_TEST_FAST="1", TTS_LANG=lang,
                   TTS_PAGE_URL=f"http://127.0.0.1:{self.server.port}/{mode}/music/x-{{id}}",
                   PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])),
                   PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "-m", "tiktok_to_spotify.tiktok_metadata", *args], env=env, cwd=self.tmp.name,
                           capture_output=True, text=True, encoding="utf-8", timeout=240)
        self.out, self.err = r.stdout, r.stderr
        return r.returncode

    def cache(self, id):
        return json.loads((self.data / "tiktok" / f"{id}.json").read_text(encoding="utf-8"))

    def test_normal_pages_are_saved_audio_lands_in_data_audio_second_run_resumes(self):
        code = self.start("ok", ["111", "222"])
        self.assertEqual(code, 0, self.out + self.err)
        e = self.cache("111")
        self.assertEqual([e["title"], e["original"], e["spotify_ids"], e["apple_ids"]],
                         ["Title 111", False, [SPOTIFY_ID], ["42"]])
        self.assertIs(e["audio_check"]["public"], True)
        self.assertEqual(e["audio_check"]["type"], "audio/mpeg")
        self.assertEqual(e["audio_file"], "audio/111.mp3")
        self.assertRegex(e["fetched_at"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual((self.data / "audio" / "111.mp3").read_bytes(), b"ID3-test-audio")
        self.assertTrue((self.data / "cover").is_dir())
        self.assertRegex(self.out, r"111: ok - Title 111")
        before = len(self.server.pages())
        self.assertEqual(self.start("ok", write_favorites=False), 0, self.out + self.err)
        self.assertRegex(self.out, r"0 still to look up")
        self.assertEqual(len(self.server.pages()), before, "the second run must not fetch a page")

    def test_refetch_fetches_everything_again(self):
        self.assertEqual(self.start("ok", ["111"]), 0, self.out + self.err)
        before = len(self.server.pages())
        self.assertEqual(self.start("ok", write_favorites=False, args=["--refetch"]), 0, self.out + self.err)
        self.assertEqual(len(self.server.pages()), before + 1)
        self.assertIn("(--refetch)", self.out)

    def test_captcha_page_exit_2_and_the_stop_message_nothing_saved(self):
        code = self.start("captcha", ["111", "222", "333"])
        self.assertEqual(code, 2, self.out + self.err)
        self.assertRegex(self.err, r"STOP: TikTok is asking for a captcha")
        self.assertEqual(list((self.data / "tiktok").iterdir()), [])
        self.assertEqual(len(self.server.pages()), 1, "no further page after the captcha")

    def test_german_captcha_page_exit_2_and_the_german_stop_message(self):
        code = self.start("captcha", ["111", "222"], lang="de")
        self.assertEqual(code, 2, self.out + self.err)
        self.assertRegex(self.err, r"STOPP: TikTok verlangt ein Captcha")
        self.assertRegex(self.out, r"111: Captcha/Verifizierung erkannt")
        self.assertRegex(self.out, r"2 gespeicherte Sounds, 2 noch nachzuschlagen")

    def test_lang_option_wins_over_the_environment(self):
        code = self.start("captcha", ["111"], lang="en", args=["--lang", "de"])
        self.assertEqual(code, 2, self.out + self.err)
        self.assertRegex(self.err, r"STOPP: TikTok verlangt ein Captcha")

    def test_three_pages_without_music_data_in_a_row_exit_2_fourth_not_fetched_nothing_saved(self):
        code = self.start("empty", ["111", "222", "333", "444"])
        self.assertEqual(code, 2, self.out + self.err)
        self.assertRegex(self.err, r"STOP: 3 pages in a row")
        self.assertEqual(list((self.data / "tiktok").iterdir()), [])
        self.assertEqual(self.server.pages("444"), [])
        self.assertEqual(len(self.server.pages()), 6, "3 sounds x (1 try + 1 retry after a timeout)")

    def test_accept_missing_saves_the_empty_ones_as_errors_and_exits_0(self):
        code = self.start("empty", ["111", "222", "333", "444"], args=["--accept-missing"])
        self.assertEqual(code, 0, self.out + self.err)
        self.assertEqual(self.cache("444")["error"], "no_music_data")

    def test_three_deleted_sounds_in_a_row_control_sound_works_go_on_exit_0(self):
        code = self.start("mixed", ["111", "911", "922", "933", "444"])
        self.assertEqual(code, 0, self.out + self.err)
        self.assertRegex(self.out, r"Checking 111, which worked before: TikTok answers there")
        for id in ("911", "922", "933"):
            e = self.cache(id)
            self.assertEqual(e["error"], "no_music_data")
            self.assertEqual(e["id"], id)
        self.assertEqual(self.cache("444")["title"], "Title 444")
        self.assertEqual(len([u for u in self.server.hits if u.endswith("/music/x-111")]), 2,
                         "111 once in the run, once as the control")
        self.assertEqual(self.server.hits.count("/clip.mp3"), 4,
                         "the control loads no audio (2 requests each for 111 and 444: check + file)")

    def test_after_the_first_sound_nothing_any_more_not_even_the_control_exit_2_block_message(self):
        code = self.start("block", ["111", "222", "333", "444", "555"])
        self.assertEqual(code, 2, self.out + self.err)
        self.assertRegex(self.err, r"STOP: 3 pages in a row.*the sound 111, which worked before, returns none")
        self.assertEqual([p.name for p in (self.data / "tiktok").iterdir()], ["111.json"])

    def test_missing_favorites_json_exit_1_and_the_message(self):
        self.data.mkdir()
        code = self.start("ok", write_favorites=False)
        self.assertEqual(code, 1)
        self.assertIn("favorites.json is missing", self.err)

    def test_invalid_ids_in_favorites_are_skipped_and_never_become_files(self):
        code = self.start("ok", ["../../evil", "111"])
        self.assertEqual(code, 0, self.out + self.err)
        self.assertEqual([p.name for p in (self.data / "tiktok").iterdir()], ["111.json"])
        self.assertFalse((Path(self.tmp.name) / "evil.json").exists())

    def test_the_log_lines_have_a_time_stamp(self):
        self.start("ok", ["111"])
        self.assertRegex(self.out, r"(?m)^\[\d\d:\d\d:\d\d\] 1 saved sound, 1 still to look up$")


if __name__ == "__main__":
    unittest.main()
