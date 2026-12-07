"""Everything in the browser: the start page and its endpoints on the review server.

Every POST needs the page's token (X-TTS-Token) and an Origin header of this server; the Host check stays. Settings
go to spotify_add.env_file() (here a .txt file in a temp folder), uploads only to <data>/upload/, progress comes from
the files the steps write. Spotify is the local fake; the servers use ports 19100-19199.
"""
import contextlib
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from tiktok_to_spotify import cli, i18n, launcher, review_page, spotify_add
from tiktok_to_spotify import review_server as srv
from fake_spotify import CLIENT_ID, FakeSpotify

PORTS = range(19100, 19200)
HEX_ID = "0123456789abcdef0123456789abcdef"  # a made-up Client ID in the right form
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def sid(n):
    return f"{n:022d}"


def free_port(skip=()):
    for port in PORTS:
        if port in skip:
            continue
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise OSError("no free port in 19100-19199")


def export_zip():
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr("user_data_tiktok.json", json.dumps({"Likes and Favorites": {"Favorite Sounds": {
            "FavoriteSoundList": [{"Date": "2026-01-02 10:00:00", "Link": "https://www.tiktok.com/music/x-7000000000000000001"}]}}}))
    return raw.getvalue()


class Base(unittest.TestCase):
    SPOTIFY = False  # True: a fake Spotify and its settings for the server

    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.data, self.state_dir = root / "data", root / "state"
        self.data.mkdir()
        self.state_dir.mkdir()
        self.settings = root / "settings.txt"
        env = mock.patch.dict(os.environ, {"TTS_DATA_DIR": str(self.data), "TTS_STATE_DIR": str(self.state_dir),
                                           "TTS_ENV_FILE": str(self.settings), "TTS_LANG": "en", "TTS_QUIET": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SPOTIFY_CLIENT_ID", None)
        spotify = None
        if self.SPOTIFY:
            self.fake = FakeSpotify(port=free_port())
            self.addCleanup(self.fake.stop)
            self.redirect_port = free_port(skip={self.fake.server.server_address[1]})
            spotify = {"api_url": self.fake.url + "/v1", "accounts_url": self.fake.url,
                       "redirect_port": self.redirect_port, "login_timeout_s": 20}
        self.browser_opened = mock.patch("webbrowser.open", side_effect=AssertionError("the server never opens a browser"))
        self.browser_opened.start()
        self.addCleanup(self.browser_opened.stop)
        taken = {self.fake.server.server_address[1], self.redirect_port} if self.SPOTIFY else set()
        for port in PORTS:
            if port in taken:
                continue
            try:
                self.server = srv.create_server("127.0.0.1", port, spotify=spotify)
                break
            except OSError:
                continue
        else:
            raise OSError("no free port in 19100-19199")
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.token = self.server.token
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    # -- requests
    def call(self, method, path, body=None, raw=None, token=True, origin=True, host=None, headers=None,
             content_type="application/json"):
        h = dict(headers or {})
        data = raw if raw is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
        if method == "POST" and data is None:
            data = b"{}"
        if data is not None:
            h.setdefault("Content-Type", content_type)
        if token is True:
            h["X-TTS-Token"] = self.token
        elif token:
            h["X-TTS-Token"] = token
        if origin is True:
            h["Origin"] = self.url
        elif origin:
            h["Origin"] = origin
        if host:
            h["Host"] = host
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=h)
        try:
            with _NO_PROXY.open(req, timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def post(self, path, body=None, **kw):
        status, raw = self.call("POST", path, body, **kw)
        return status, json.loads(raw or b"null")

    def state(self):
        status, raw = self.call("GET", "/api/state")
        self.assertEqual(status, 200, raw)
        return json.loads(raw)

    def wait(self, predicate, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            s = self.state()
            if predicate(s):
                return s
            time.sleep(0.1)
        self.fail(f"timed out, last state: {s}")

    def upload(self, raw, name="export.zip", **kw):
        headers = {"X-TTS-Filename": urllib.parse.quote(name)}
        status, answer = self.call("POST", "/api/upload", raw=raw, headers=headers,
                                   content_type="application/octet-stream", **kw)
        return status, json.loads(answer or b"null")

    def write(self, name, value):
        path = self.data / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")


POSTS = ("/api/decision", "/api/target", "/api/client-id", "/api/connect", "/api/upload", "/api/run",
         "/api/add/preview", "/api/add")


class TokenOriginHostTest(Base):
    def test_start_page_at_root_carries_the_token_only_when_served(self):
        status, raw = self.call("GET", "/")
        self.assertEqual(status, 200)
        page = raw.decode("utf-8")
        self.assertIn(f'<meta name="tts-token" content="{self.token}">', page)
        self.assertGreaterEqual(len(self.token), 32)
        # the review page on disk has only the placeholder; the server puts the token in when it sends it
        self.write("classification.json", [{"music_id": "1", "category": "exact", "tiktok": {"title": "A"},
                                            "candidate": {"spotify_id": sid(1)}}])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(review_page.main([]), 0)
        on_disk = (self.data / "review.html").read_text(encoding="utf-8")
        self.assertNotIn(self.token, on_disk)
        self.assertIn(srv.TOKEN_PLACEHOLDER, on_disk)
        status, raw = self.call("GET", "/review.html")
        self.assertEqual(status, 200)
        self.assertIn(f'<meta name="tts-token" content="{self.token}">', raw.decode("utf-8"))
        self.assertNotIn(srv.TOKEN_PLACEHOLDER, raw.decode("utf-8"))

    def test_every_post_needs_the_token(self):
        for path in POSTS:
            for token in (None, "wrong", self.token[:-1]):
                with self.subTest(path=path, token=token):
                    self.assertEqual(self.post(path, {"save_to": "show"}, token=token)[0], 403)
        self.assertFalse(self.settings.exists(), "nothing may be written")

    def test_every_post_needs_our_origin(self):
        for path in POSTS:
            for origin in (None, "https://evil.example", "null", f"http://127.0.0.1:{self.port + 1}"):
                with self.subTest(path=path, origin=origin):
                    self.assertEqual(self.post(path, {"save_to": "show"}, origin=origin)[0], 403)
        self.assertFalse(self.settings.exists(), "nothing may be written")
        self.assertEqual(self.post("/api/target", {"save_to": "show"}, origin=f"http://localhost:{self.port}")[0], 200)

    def test_foreign_host_is_refused(self):
        host = f"evil.example:{self.port}"
        for path in ("/", "/review.html", "/api/state"):
            with self.subTest(path=path):
                self.assertEqual(self.call("GET", path, host=host)[0], 403)
        for path in POSTS:
            with self.subTest(path=path):
                self.assertEqual(self.post(path, {"save_to": "show"}, host=host)[0], 403)
        self.assertFalse(self.settings.exists())

    def test_pages_cannot_be_framed_and_are_not_cached(self):
        req = urllib.request.Request(self.url + "/")
        with _NO_PROXY.open(req, timeout=10) as r:
            self.assertEqual(r.headers["X-Frame-Options"], "DENY")
            self.assertIn("frame-ancestors 'none'", r.headers["Content-Security-Policy"])
            self.assertEqual(r.headers["Cache-Control"], "no-store")


class TargetTest(Base):
    def test_save_to_is_written_to_the_settings_file(self):
        self.assertEqual(self.post("/api/target", {"save_to": "liked"})[0], 200)
        self.assertEqual(spotify_add.env_value(self.settings, "SAVE_TO"), "liked")
        self.assertEqual(self.state()["target"], "liked")
        self.assertEqual(self.post("/api/target", {"save_to": "show"})[0], 200)
        self.assertEqual(spotify_add.env_value(self.settings, "SAVE_TO"), "show")
        status, _ = self.post("/api/target", {"save_to": "playlist", "playlist_name": "  My finds  "})
        self.assertEqual(status, 200)
        self.assertEqual(spotify_add.env_value(self.settings, "SAVE_TO"), "playlist")
        self.assertEqual(json.loads((self.data / "playlist.json").read_text(encoding="utf-8"))["name"], "My finds")
        s = self.state()
        self.assertEqual((s["target"], s["playlist"]), ("playlist", "My finds"))

    def test_bad_values_write_nothing(self):
        for body in ({"save_to": "everywhere"}, {"save_to": "playlist", "playlist_name": "   "}, {"save_to": 3}, [1]):
            with self.subTest(body=body):
                self.assertEqual(self.post("/api/target", body)[0], 400)
        self.assertFalse(self.settings.exists())

    def test_no_line_yet_means_not_chosen(self):
        self.assertIsNone(self.state()["target"])

    def test_the_review_page_follows_a_new_target(self):
        self.write("classification.json", [{"music_id": "1", "category": "exact", "tiktok": {"title": "A"},
                                            "candidate": {"spotify_id": sid(1)}}])
        self.assertEqual(self.post("/api/target", {"save_to": "show"})[0], 200)
        page = (self.data / "review.html").read_text(encoding="utf-8")
        self.assertIn(i18n.t("page.btn_add_show"), page)


class ClientIdTest(Base):
    def test_checked_saved_and_shown_only_masked(self):
        status, answer = self.post("/api/client-id", {"client_id": "not-an-id"})
        self.assertEqual(status, 400)
        self.assertEqual(answer["key"], "web.client_id_invalid")
        self.assertFalse(self.settings.exists())
        self.assertEqual(self.post("/api/client-id", {"client_id": f"  {HEX_ID} "})[0], 200)
        self.assertEqual(spotify_add.env_value(self.settings, "SPOTIFY_CLIENT_ID"), HEX_ID)
        status, raw = self.call("GET", "/api/state")
        self.assertNotIn(HEX_ID, raw.decode("utf-8"))
        self.assertEqual(json.loads(raw)["spotify"]["client_id"], "…" + HEX_ID[-4:])


class UploadTest(Base):
    def setUp(self):
        super().setUp()
        self.runs = []
        patcher = mock.patch.object(srv.App, "start_run", lambda app, export, accept_missing=False:
                                    self.runs.append((Path(export), accept_missing)) or True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def files(self):
        return sorted(str(p.relative_to(self.data)).replace("\\", "/") for p in self.data.rglob("*") if p.is_file())

    def test_the_limit_is_its_own_constant(self):
        self.assertEqual(srv.UPLOAD_MAX, 100 * 1024 * 1024)
        self.assertNotEqual(srv.UPLOAD_MAX, srv.MAX_BODY)
        self.assertEqual(review_page.UPLOAD_MB * 1024 * 1024, srv.UPLOAD_MAX)  # what the page names
        self.assertEqual(self.state()["upload_max"], srv.UPLOAD_MAX)

    def test_zip_lands_in_upload_and_starts_the_run(self):
        raw = export_zip()
        status, answer = self.upload(raw, "../../outside.zip")
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.files(), ["upload/tiktok-export.zip"])
        self.assertEqual((self.data / "upload" / "tiktok-export.zip").read_bytes(), raw)
        self.assertEqual(self.runs, [(self.data / "upload" / "tiktok-export.zip", False)])
        self.assertFalse((Path(self.tmp.name) / "outside.zip").exists())

    def test_json_is_accepted_too(self):
        status, answer = self.upload(b'\xef\xbb\xbf  {"Activity": {}}', "user_data.JSON")
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.files(), ["upload/tiktok-export.json"])

    def test_other_types_get_the_export_text(self):
        for name, raw in (("export.txt", export_zip()), ("export.html", b"<html>"), ("export.zip", b"not a zip"),
                          ("export.json", b"PK\x03\x04 a zip named json"), ("export", b"{}")):
            with self.subTest(name=name):
                status, answer = self.upload(raw, name)
                self.assertEqual(status, 400)
                self.assertEqual(answer["key"], "web.upload_type")
                self.assertIn("Choose JSON", answer["error"])  # the export_how text
        self.assertEqual(self.files(), [])
        self.assertEqual(self.runs, [])

    def test_too_large_is_refused_before_reading(self):
        with mock.patch.object(srv, "UPLOAD_MAX", 1000):
            status, answer = self.upload(b"PK\x03\x04" + b"x" * 2000, "export.zip")
        self.assertEqual(status, 413)
        self.assertEqual(answer["key"], "web.upload_too_large")
        self.assertEqual(self.files(), [])

    def test_empty_upload_is_refused(self):
        self.assertEqual(self.upload(b"", "export.zip")[0], 400)
        self.assertEqual(self.files(), [])

    def answer_before_the_whole_body(self, first, rest, name):
        """Sends the headers and `first`, waits a second for an early answer, then sends `rest`. Returns (early bytes,
        the status line read after the whole body)."""
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(s.close)
        s.sendall((f"POST /api/upload HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nOrigin: {self.url}\r\n"
                   f"X-TTS-Token: {self.token}\r\nX-TTS-Filename: {name}\r\n"
                   f"Content-Type: application/octet-stream\r\nContent-Length: {len(first) + len(rest)}\r\n\r\n"
                   ).encode("ascii") + first)
        s.settimeout(1)
        try:
            early = s.recv(64)
        except socket.timeout:
            early = b""
        s.settimeout(10)
        s.sendall(rest)
        answer = early + s.recv(64)
        return early, answer.split(b"\r\n", 1)[0]

    def test_a_refused_large_upload_is_read_to_the_end_before_the_answer(self):
        # otherwise the browser, still sending, sees a broken connection and the page says "server not reachable"
        # instead of the reason (seen in Chrome with 2 MB and 20 MB)
        rest = b"x" * (2 * 1024 * 1024)
        early, status = self.answer_before_the_whole_body(b"x" * 100_000, rest, "export.txt")
        self.assertEqual(early, b"", "answered before the body was read")
        self.assertIn(b" 400 ", status + b" ")
        self.server.RequestHandlerClass.app.run = {"state": "running", "step": 0, "code": None, "message": None}
        early, status = self.answer_before_the_whole_body(b"PK\x03\x04" + b"x" * 100_000, rest, "export.zip")
        self.assertEqual(early, b"", "answered before the body was read")
        self.assertIn(b" 409 ", status + b" ")
        self.assertEqual(self.files(), [])

    def test_an_upload_from_a_tab_with_an_old_token_gets_the_reason(self):
        # after a restart the browser may bring back the old tab: its upload must get "reload the page", not a
        # broken connection
        self.token = "x" * len(self.token)
        early, status = self.answer_before_the_whole_body(b"PK\x03\x04" + b"x" * 100_000, b"x" * (2 * 1024 * 1024),
                                                          "export.zip")
        self.assertEqual(early, b"", "answered before the body was read")
        self.assertIn(b" 403 ", status + b" ")
        self.assertEqual(self.files(), [])

    def test_an_upload_that_stops_halfway_frees_the_lock_after_the_timeout(self):
        # a browser closes the connection; another program might keep it open and hold the upload lock for ever
        handler = self.server.RequestHandlerClass
        self.assertTrue(handler.timeout and handler.timeout <= 120, handler.timeout)  # None = wait for ever
        handler.timeout = 1  # the same rule, quicker
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(s.close)
        s.sendall((f"POST /api/upload HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nOrigin: {self.url}\r\n"
                   f"X-TTS-Token: {self.token}\r\nX-TTS-Filename: export.zip\r\n"
                   f"Content-Type: application/octet-stream\r\nContent-Length: 200000\r\n\r\n").encode("ascii")
                  + b"PK\x03\x04" + b"x" * 70_000)  # past the first 64 KiB, then silence
        time.sleep(0.3)
        self.assertEqual(self.upload(export_zip(), "export.zip")[0], 409)  # the silent one holds the lock
        time.sleep(1.5)
        status, answer = self.upload(export_zip(), "export.zip")
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.files(), ["upload/tiktok-export.zip"])

    def test_two_uploads_at_once_do_not_both_write(self):
        app = self.server.RequestHandlerClass.app
        with app.upload_lock:  # another upload is being written right now
            status, answer = self.upload(export_zip(), "export.zip")
        self.assertEqual((status, answer["key"]), (409, "web.busy"))
        self.assertEqual(self.files(), [])
        self.assertEqual(self.runs, [])


class RunTest(Base):
    def fake_steps(self, codes, seen):
        def steps(export, refetch=False, accept_missing=False):
            seen.append((Path(export), accept_missing))
            return [(f"step {i}", [sys.executable, "-c", f"import sys; sys.exit({code})"]) for i, code in enumerate(codes)]
        return steps

    def test_progress_comes_from_the_files(self):
        self.write("favorites.json", [{"music_id": m} for m in ("11", "12", "13")])
        self.write("tiktok/11.json", {"spotify_ids": [sid(1), sid(2)]})
        self.write("tiktok/12.json", {"spotify_ids": [sid(2)]})
        self.write("tiktok/99.json", {"spotify_ids": [sid(9)]})  # from an older export: not a favorite now
        self.write(f"spotify/{sid(1)}.json", {"title": "x"})
        run = self.state()["run"]
        self.assertEqual((run["favorites"], run["tiktok_done"]), (3, 2))
        # the Spotify step looks up every song any cached sound names (spotify_pages.collect_ids): the same list here
        self.assertEqual((run["spotify_total"], run["spotify_done"]), (3, 1))

    def test_a_run_goes_through_the_steps_and_names_each_by_its_index(self):
        seen = []
        (self.data / "upload").mkdir()
        export = self.data / "upload" / "tiktok-export.zip"
        export.write_bytes(export_zip())
        with mock.patch.object(srv.cli, "check_prerequisites", return_value=True), \
                mock.patch.object(srv.pipeline, "steps", self.fake_steps([0, 0, 0], seen)):
            self.assertEqual(self.post("/api/run", {})[0], 200)
            run = self.wait(lambda s: s["run"]["state"] != "running")["run"]
        self.assertEqual(run["state"], "done")
        self.assertEqual(run["step"], 2)
        self.assertEqual(seen, [(export, False)])
        self.assertEqual(self.state()["run"]["step_keys"][:2], ["cli.step_export", "cli.step_tiktok"])

    def test_exit_2_stops_and_can_be_resumed_with_missing_sounds_accepted(self):
        seen = []
        (self.data / "upload").mkdir()
        export = self.data / "upload" / "tiktok-export.json"
        export.write_text("{}", encoding="utf-8")
        with mock.patch.object(srv.cli, "check_prerequisites", return_value=True), \
                mock.patch.object(srv.pipeline, "steps", self.fake_steps([0, 2, 0], seen)):
            self.assertEqual(self.post("/api/run", {})[0], 200)
            run = self.wait(lambda s: s["run"]["state"] != "running")["run"]
            self.assertEqual((run["state"], run["code"], run["step"]), ("stopped", 2, 1))
            self.assertEqual(self.post("/api/run", {"accept_missing": True})[0], 200)
            self.wait(lambda s: s["run"]["state"] != "running")
        self.assertEqual(seen, [(export, False), (export, True)])

    def test_missing_prerequisites_stop_before_any_step(self):
        seen = []
        (self.data / "upload").mkdir()
        (self.data / "upload" / "tiktok-export.zip").write_bytes(export_zip())

        def check(with_browser=False, out=print):
            out("Playwright for Python is missing.")
            return False
        with mock.patch.object(srv.cli, "check_prerequisites", side_effect=check), \
                mock.patch.object(srv.pipeline, "steps", self.fake_steps([0], seen)):
            self.assertEqual(self.post("/api/run", {})[0], 200)
            run = self.wait(lambda s: s["run"]["state"] != "running")["run"]
        self.assertEqual(run["state"], "failed")
        self.assertIn("Playwright for Python is missing.", run["message"])
        self.assertEqual(seen, [])

    def test_after_a_restart_a_stopped_run_is_still_stopped_not_done(self):
        seen = []
        self.write("classification.json", [])  # from an earlier export
        (self.data / "upload").mkdir()
        (self.data / "upload" / "tiktok-export.zip").write_bytes(export_zip())
        with mock.patch.object(srv.cli, "check_prerequisites", return_value=True), \
                mock.patch.object(srv.pipeline, "steps", self.fake_steps([0, 2, 0], seen)):
            self.assertEqual(self.post("/api/run", {})[0], 200)
            self.assertEqual(self.wait(lambda s: s["run"]["state"] != "running")["run"]["state"], "stopped")
        restarted = srv.App(self.data).run_state()  # a new server process reads only the files
        self.assertEqual((restarted["state"], restarted["code"], restarted["step"]), ("stopped", 2, 1))
        # a run that finishes later (also one from the terminal) writes a newer classification.json: done
        later = (self.data / srv.RUN_MARKER).stat().st_mtime + 10
        os.utime(self.data / "classification.json", (later, later))
        self.assertEqual(srv.App(self.data).run_state()["state"], "done")

    def test_the_marker_is_on_disk_before_the_page_can_see_the_state(self):
        # the other way round, a restart right after "stopped" showed found the old marker (seen once in a full run)
        app, written, real = self.server.RequestHandlerClass.app, [], srv.write_json_atomic

        def spy(path, value):
            if Path(path).name == srv.RUN_MARKER:
                written.append((value["state"], value["step"], app.run["state"], app.run["step"]))
            return real(path, value)
        (self.data / "upload").mkdir()
        (self.data / "upload" / "tiktok-export.zip").write_bytes(export_zip())
        with mock.patch.object(srv, "write_json_atomic", spy), \
                mock.patch.object(srv.cli, "check_prerequisites", return_value=True), \
                mock.patch.object(srv.pipeline, "steps", self.fake_steps([0, 2, 0], [])):
            self.assertEqual(self.post("/api/run", {})[0], 200)
            self.wait(lambda s: s["run"]["state"] != "running")
        # (marker state, marker step, what /api/state showed while it was written): each one before memory moves on
        self.assertEqual(written, [("running", None, "running", None), ("running", 0, "running", None),
                                   ("running", 1, "running", 0), ("stopped", 1, "running", 1)])

    def test_a_run_cut_off_by_the_end_of_the_server_can_be_continued(self):
        self.write(srv.RUN_MARKER, {"state": "running", "step": 1, "code": None})
        self.assertEqual(srv.App(self.data).run_state()["state"], "stopped")

    def test_a_run_cut_off_by_the_end_of_the_server_says_so(self):
        # not the captcha text ("wait a few hours"): the tool was closed, it can go on at once
        self.write(srv.RUN_MARKER, {"state": "running", "step": 1, "code": None})
        self.assertIs(srv.App(self.data).run_state()["cut_off"], True)
        self.write(srv.RUN_MARKER, {"state": "stopped", "step": 1, "code": 2})
        self.assertIs(srv.App(self.data).run_state()["cut_off"], False)

    def test_a_newer_export_read_in_the_terminal_is_not_done_yet(self):
        # the terminal writes no marker; every run rewrites favorites.json first, classification.json last
        self.write(srv.RUN_MARKER, {"state": "done", "step": 4, "code": 0})
        self.write("classification.json", [])
        self.write("favorites.json", [{"music_id": "1"}])
        later = (self.data / "classification.json").stat().st_mtime + 10
        os.utime(self.data / "favorites.json", (later, later))
        self.assertEqual(srv.App(self.data).run_state()["state"], "incomplete")
        os.utime(self.data / "classification.json", (later + 5, later + 5))  # that run has finished
        self.assertEqual(srv.App(self.data).run_state()["state"], "done")

    def test_run_without_an_upload_is_refused(self):
        status, answer = self.post("/api/run", {})
        self.assertEqual(status, 400)
        self.assertEqual(answer["key"], "web.no_upload")


class SpotifyFlowTest(Base):
    SPOTIFY = True

    def setUp(self):
        super().setUp()
        self.settings.write_text(f"SAVE_TO=liked\nSPOTIFY_CLIENT_ID={CLIENT_ID}\n", encoding="utf-8")

    def connect(self):
        status, answer = self.post("/api/connect", {})
        self.assertEqual(status, 200, answer)
        url = answer["url"]
        self.assertTrue(url.startswith(self.fake.url + "/authorize?"), url)
        self.assertIn(f"redirect_uri=http%3A%2F%2F127.0.0.1%3A{self.redirect_port}%2Fcallback", url)
        with _NO_PROXY.open(url, timeout=10) as r:  # what the browser does: Spotify sends it back to the callback
            self.assertEqual(r.status, 200)
        return self.wait(lambda s: s["spotify"]["login"] != "waiting")

    def test_connect_logs_in_through_a_background_thread_and_the_status_says_so(self):
        self.assertFalse(self.state()["spotify"]["connected"])
        s = self.connect()
        self.assertEqual(s["spotify"]["login"], "done", s)
        self.assertTrue(s["spotify"]["connected"])
        self.assertTrue(s["spotify"]["scopes_ok"])
        self.assertIn("user-library-modify", self.fake.scope)
        status, raw = self.call("GET", "/api/state")
        self.assertNotIn("SECRET", raw.decode("utf-8"))

    def test_connect_without_a_client_id_says_what_is_missing(self):
        self.settings.write_text("SAVE_TO=liked\n", encoding="utf-8")
        status, answer = self.post("/api/connect", {})
        self.assertEqual(status, 400)
        self.assertEqual(answer["key"], "web.client_id_missing")

    def test_preview_then_add_exactly_the_listed_songs(self):
        self.connect()
        self.write("classification.json", [
            {"music_id": "1", "category": "exact", "tiktok": {"title": "One"},
             "candidate": {"spotify_id": sid(1), "title": "One (Spotify)", "artists": ["Band"]}},
            {"music_id": "2", "category": "exact", "tiktok": {"title": "Two"}, "candidate": {"spotify_id": sid(2)}},
            {"music_id": "3", "category": "check", "tiktok": {"title": "Three"}, "candidate": {"spotify_id": sid(3)}},
        ])
        self.fake.liked = [sid(2)]
        status, preview = self.post("/api/add/preview", {})
        self.assertEqual(status, 200, preview)
        self.assertEqual((preview["target"], preview["count"], preview["present"]), ("liked", 1, 1))
        self.assertEqual(preview["songs"], [{"title": "One", "spotify_title": "One (Spotify)", "artists": "Band",
                                             "spotify_id": sid(1)}])
        self.write("decisions.json", {"3": {"action": "add", "time": "2026-12-07T10:00:00+0100"}})  # after the yes
        status, answer = self.post("/api/add", {"ids": preview["ids"], "target": "liked"})
        self.assertEqual(status, 200, answer)
        add = self.wait(lambda s: s["add"]["state"] not in ("running",))["add"]
        self.assertEqual((add["state"], add["added"], add["present"], add["rejected"]), ("done", 1, 1, 0), add)
        self.assertEqual(sorted(self.fake.liked), [sid(1), sid(2)], "song 3 was not on the list the user said yes to")
        status, raw = self.call("GET", "/api/state")
        self.assertNotIn("SECRET", raw.decode("utf-8"))

    def test_add_refuses_when_the_playlist_changed_after_the_list(self):
        self.assertEqual(self.post("/api/target", {"save_to": "playlist", "playlist_name": "Mix A"})[0], 200)
        self.connect()
        self.write("classification.json", [
            {"music_id": "1", "category": "exact", "tiktok": {"title": "One"}, "candidate": {"spotify_id": sid(1)}}])
        status, preview = self.post("/api/add/preview", {})
        self.assertEqual((status, preview.get("playlist")), (200, "Mix A"), preview)
        self.assertEqual(self.post("/api/target", {"save_to": "playlist", "playlist_name": "Mix B"})[0], 200)
        before = len(self.fake.calls())
        for shown in (preview["playlist_key"], None):  # the key the list came with, or none at all
            body = {"ids": preview["ids"], "target": "playlist"}
            if shown:
                body["playlist_key"] = shown
            status, answer = self.post("/api/add", body)
            self.assertEqual((status, answer.get("key")), (409, "web.list_changed"), answer)
        self.assertEqual(len(self.fake.calls()), before, "nothing was sent to Spotify")
        status, preview = self.post("/api/add/preview", {})
        self.assertEqual(preview["playlist"], "Mix B")
        status, answer = self.post("/api/add", {"ids": preview["ids"], "target": "playlist",
                                                "playlist_key": preview["playlist_key"]})
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.wait(lambda s: s["add"]["state"] != "running")["add"]["playlist"], "Mix B")

    def test_add_works_after_the_playlist_was_renamed_in_spotify(self):
        # the list shows the playlist's real name; the check must not take the rename for a different playlist
        self.assertEqual(self.post("/api/target", {"save_to": "playlist", "playlist_name": "Mix A"})[0], 200)
        self.connect()
        self.write("classification.json", [
            {"music_id": "1", "category": "exact", "tiktok": {"title": "One"}, "candidate": {"spotify_id": sid(1)}}])
        status, preview = self.post("/api/add/preview", {})
        status, answer = self.post("/api/add", {"ids": preview["ids"], "target": "playlist",
                                                "playlist_key": preview["playlist_key"]})
        self.assertEqual(status, 200, answer)
        self.wait(lambda s: s["add"]["state"] != "running")
        self.fake.playlists[0]["name"] = "Mix A (renamed)"  # the user renames it in the Spotify app
        self.write("classification.json", [
            {"music_id": "1", "category": "exact", "tiktok": {"title": "One"}, "candidate": {"spotify_id": sid(1)}},
            {"music_id": "2", "category": "exact", "tiktok": {"title": "Two"}, "candidate": {"spotify_id": sid(2)}}])
        status, preview = self.post("/api/add/preview", {})
        self.assertEqual((status, preview["playlist"], preview["count"]), (200, "Mix A (renamed)", 1), preview)
        status, answer = self.post("/api/add", {"ids": preview["ids"], "target": "playlist",
                                                "playlist_key": preview["playlist_key"]})
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.wait(lambda s: s["add"]["state"] != "running")["add"]["playlist"], "Mix A (renamed)")
        self.assertEqual(len(self.fake.playlists), 1, "no second playlist was created")
        self.assertIn(sid(2), self.fake.items[self.fake.playlists[0]["id"]])

    def test_add_refuses_when_step_1_was_changed_and_changed_back_after_the_list(self):
        # the same name again is not the same playlist: a new name in step 1 drops the stored id, so "Mix A" now
        # means a new playlist of that name, not the renamed one the list named
        self.assertEqual(self.post("/api/target", {"save_to": "playlist", "playlist_name": "Mix A"})[0], 200)
        self.connect()
        self.write("classification.json", [
            {"music_id": "1", "category": "exact", "tiktok": {"title": "One"}, "candidate": {"spotify_id": sid(1)}}])
        status, preview = self.post("/api/add/preview", {})
        self.post("/api/add", {"ids": preview["ids"], "target": "playlist", "playlist_key": preview["playlist_key"]})
        self.wait(lambda s: s["add"]["state"] != "running")
        self.fake.playlists[0]["name"] = "Mix A (renamed)"
        self.write("classification.json", [
            {"music_id": "1", "category": "exact", "tiktok": {"title": "One"}, "candidate": {"spotify_id": sid(1)}},
            {"music_id": "2", "category": "exact", "tiktok": {"title": "Two"}, "candidate": {"spotify_id": sid(2)}}])
        status, preview = self.post("/api/add/preview", {})
        self.assertEqual(preview["playlist"], "Mix A (renamed)")
        for name in ("Mix B", "Mix A"):  # a second tab, before the click
            self.assertEqual(self.post("/api/target", {"save_to": "playlist", "playlist_name": name})[0], 200)
        status, answer = self.post("/api/add", {"ids": preview["ids"], "target": "playlist",
                                                "playlist_key": preview["playlist_key"]})
        self.assertEqual((status, answer.get("key")), (409, "web.list_changed"), answer)
        self.assertEqual(len(self.fake.playlists), 1, "no new playlist was created")

    def test_add_refuses_bad_ids_and_show(self):
        for body in ({"ids": ["short"], "target": "liked"}, {"ids": [sid(1)], "target": "show"},
                     {"ids": sid(1), "target": "liked"}, {"target": "liked"}):
            with self.subTest(body=body):
                self.assertEqual(self.post("/api/add", body)[0], 400)
        self.assertEqual(self.fake.calls(), [])


class ShowTest(Base):
    def test_show_lists_links_and_calls_nothing(self):
        self.settings.write_text("SAVE_TO=show\n", encoding="utf-8")
        self.write("classification.json", [
            {"music_id": "1", "category": "exact", "tiktok": {"title": "One"},
             "candidate": {"spotify_id": sid(1), "title": "One (Spotify)", "artists": ["Band"]}}])
        status, preview = self.post("/api/add/preview", {})
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview["target"], "show")
        self.assertEqual(preview["songs"][0]["url"], f"https://open.spotify.com/track/{sid(1)}")
        self.assertFalse(self.state()["spotify"]["connected"])


class ReviewPageTest(unittest.TestCase):
    def test_the_review_page_sends_the_token_and_links_back_to_the_start_page(self):
        page = review_page.build_page([{"music_id": "1", "category": "check", "tiktok": {"title": "A"},
                                        "candidate": {"spotify_id": sid(1)}}])
        self.assertIn(f'<meta name="tts-token" content="{srv.TOKEN_PLACEHOLDER}">', page)
        self.assertIn("'X-TTS-Token'", page)
        self.assertIn('href="/"', page)


class CommandTest(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)

    def test_no_arguments_starts_the_server_and_opens_the_start_page(self):
        with mock.patch.object(launcher, "start", return_value=("started", None)) as start, \
                mock.patch("webbrowser.open") as opened, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main([]), 0)
        start.assert_called_once_with(launcher.PORT)
        opened.assert_called_once_with(f"http://127.0.0.1:{launcher.PORT}/")

    def test_review_stop_works_before_any_run(self):
        # the server also runs when there is no review page yet (the start page needs it)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TTS_DATA_DIR": tmp}), \
                mock.patch.object(cli.subprocess, "run", return_value=mock.Mock(returncode=0)) as run, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["review", "--stop"]), 0)
        self.assertIn("--stop", run.call_args[0][0])

    def test_review_opens_the_review_page_itself(self):
        with mock.patch.object(launcher, "start", return_value=("already_running", None)), \
                mock.patch("webbrowser.open") as opened, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(launcher.main(["launcher", "--port", "19150", "--review"]), 0)
        opened.assert_called_once_with("http://127.0.0.1:19150/review.html")

    def test_double_click_files_start_without_arguments(self):
        root = Path(cli.__file__).resolve().parent.parent
        cmd = (root / "Start.cmd").read_text(encoding="utf-8")
        sh = (root / "Start.command").read_text(encoding="utf-8")
        self.assertEqual(sorted(p.name for p in root.glob("Open review page*")), [], "old names are gone")
        self.assertIn('call "%~dp0tiktok-to-spotify.cmd"\n', cmd.replace("\r\n", "\n"))
        self.assertIn('"$DIR/tiktok-to-spotify" ||', sh)


if __name__ == "__main__":
    unittest.main()
