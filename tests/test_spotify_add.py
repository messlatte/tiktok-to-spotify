import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # fake_spotify lives next to this file
from fake_spotify import CLIENT_ID, CODE, REFRESH, FakeSpotify  # noqa: E402

from tiktok_to_spotify import i18n, paths  # noqa: E402
from tiktok_to_spotify import spotify_add as sa  # noqa: E402

TIME = "2026-12-05T10:00:00+0100"
PLAYLIST = "TikTok favorites"  # default name in English
ME = "user-test"  # the fake's own user id (FakeSpotify.me)


def sid(n):
    return f"{n:022d}"


def entry(mid, category, candidate=None, title=None):
    return {"music_id": mid, "category": category,
            "tiktok": {"title": title or f"Title {mid}"} if category != "unavailable" else None,
            "candidate": {"spotify_id": candidate} if candidate else None}


def decision(action, time=TIME, spotify_id=None):
    e = {"action": action, "time": time}
    if spotify_id:
        e["spotify_id"] = spotify_id
    return e


class ChoiceTest(unittest.TestCase):
    def test_all_categories(self):
        classification = [
            entry("1", "exact", sid(1)),                    # no decision: in
            entry("2", "exact", sid(2)),                    # skip: out
            entry("3", "exact", sid(3)),                    # add with its own id: the decision's id
            entry("4", "check", sid(4)),                    # no decision: out
            entry("5", "check", sid(5)),                    # add without id: the candidate's
            entry("6", "check", sid(6)),                    # add with its own id
            entry("7", "unknown"),                          # add, id only in the decision
            entry("8", "unknown"),                          # add without any id: invalid
            entry("9", "unknown"),                          # skip
            entry("10", "unavailable"),                     # never, not even with add
            entry("11", "exact", sid(11)),                  # reset = no decision: in
            entry("12", "check", sid(12)),                  # reset: out
            entry("13", "check", "broken"),                 # add, candidate is not a valid id
        ]
        decisions = {
            "2": decision("skip"), "3": decision("add", spotify_id=sid(33)), "5": decision("add"),
            "6": decision("add", spotify_id=sid(66)), "7": decision("add", spotify_id=sid(77)),
            "8": decision("add"), "9": decision("skip"), "10": decision("add", spotify_id=sid(100)),
            "11": decision("reset"), "12": decision("reset"), "13": decision("add"),
        }
        tracks, skipped = sa.choose_tracks(classification, decisions)
        self.assertEqual([(t["music_id"], t["spotify_id"]) for t in tracks],
                         [("1", sid(1)), ("3", sid(33)), ("5", sid(5)), ("6", sid(66)), ("7", sid(77)), ("11", sid(11))])
        self.assertEqual(skipped, {"not_chosen": 4, "unavailable": 1, "invalid_id": 2, "duplicate_in_run": 0})

    def test_newest_decision_wins(self):
        classification = [entry("1", "check", sid(1)), entry("2", "check", sid(2)), entry("3", "exact", sid(3)),
                          entry("4", "check", sid(4))]
        decisions = {
            # skip comes first in the list but is older
            "1": [decision("add", "2026-12-05T11:00:00+0100"), decision("skip", "2026-12-05T10:00:00+0100")],
            # add is newer than skip
            "2": [decision("skip", "2026-12-05T10:00:00+0100"), decision("add", "2026-12-05T10:30:00+0100")],
            # reset is the newest: exact counts as without decision again
            "3": [decision("skip", "2026-12-05T10:00:00+0100"), decision("reset", "2026-12-05T12:00:00+0100")],
            # 10:00 +0100 is earlier than 09:30 +0000 (= 10:30 +0100), although the string is larger
            "4": [decision("skip", "2026-12-05T10:00:00+0100"), decision("add", "2026-12-05T09:30:00+0000")],
        }
        tracks, _ = sa.choose_tracks(classification, decisions)
        self.assertEqual([t["music_id"] for t in tracks], ["1", "2", "3", "4"])
        # and the other way round: the newest is skip
        decisions["1"] = [decision("add", "2026-12-05T09:00:00+0100"), decision("skip", "2026-12-05T09:05:00+0100")]
        decisions["3"] = [decision("reset", "2026-12-05T09:00:00+0100"), decision("skip", "2026-12-05T09:05:00+0100")]
        tracks, _ = sa.choose_tracks(classification, decisions)
        self.assertEqual([t["music_id"] for t in tracks], ["2", "4"])
        self.assertEqual(sa.latest_decision(decision("reset")), None)

    def test_duplicate_ids_in_run(self):
        classification = [entry("1", "exact", sid(1)), entry("2", "exact", sid(1)), entry("3", "check", sid(9))]
        tracks, skipped = sa.choose_tracks(classification, {"3": decision("add", spotify_id=sid(1))})
        self.assertEqual([t["spotify_id"] for t in tracks], [sid(1)])
        self.assertEqual(skipped["duplicate_in_run"], 2)


class RunBase(unittest.TestCase):
    PLAYLIST = PLAYLIST
    SAVE_TO = "playlist"  # the tests from before the setting existed test the playlist; LikedTest sets "liked"

    def setUp(self):
        self.fake = FakeSpotify(page_max=2)
        self.fake.me = ME
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        self.env_file = Path(self.tmp.name) / "none.env"  # no Client ID in it (the environment has it)
        self.env_file.write_text(f"SAVE_TO={self.SAVE_TO}\n", encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {
            "TTS_DATA_DIR": str(self.data), "SPOTIFY_CLIENT_ID": CLIENT_ID,
            "TTS_ENV_FILE": str(self.env_file),
            "TTS_STATE_DIR": str(Path(self.tmp.name) / "state")})
        self.env.start()
        i18n.set_language("en")
        self.pauses = []
        self.addCleanup(i18n.set_language, None)
        self.addCleanup(self.env.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.fake.stop)

    def classification(self, n, category="exact"):
        data = [entry(str(i), category, sid(i), f"Song {i}") for i in range(1, n + 1)]
        (self.data / "classification.json").write_text(json.dumps(data), encoding="utf-8")

    def token(self, access="ACCESS-TOKEN-SECRET-0", expires_at=None):
        (self.data / "spotify_token.json").write_text(json.dumps({
            "access_token": access, "refresh_token": REFRESH, "expires_at": expires_at or 9e12}), encoding="utf-8")

    def run_main(self, *argv, **kw):
        out, err = io.StringIO(), io.StringIO()
        settings = {"api_url": self.fake.url, "accounts_url": self.fake.url, "sleep": self.pauses.append,
                    "redirect_port": 0, "open_browser": self.browser}
        settings.update(kw)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sa.main(list(argv), **settings)
        self.out, self.err = out.getvalue(), err.getvalue()
        self.no_secrets()
        return code

    def no_secrets(self):
        """After EVERY run: no token, code, verifier or client id in the output or the log."""
        secret = {"ACCESS-TOKEN-SECRET-0", "ACCESS-TOKEN-SECRET-1", "ACCESS-TOKEN-SECRET-2", REFRESH, CODE, CLIENT_ID}
        secret |= {a["body"].get("code_verifier") for a in self.fake.calls("POST", "/api/token")} - {None, ""}
        path = self.data / "spotify-log.jsonl"
        log = path.read_text(encoding="utf-8") if path.exists() else ""
        for s in secret:
            for name, text in (("stdout", self.out), ("stderr", self.err), ("log", log)):
                self.assertNotIn(s, text, f"secret in {name}")

    def browser(self, url):
        """Replaces the browser: fetches the login address in the background (the fake redirects to the callback)."""
        def go():
            try:
                urllib.request.urlopen(url, timeout=10).read()
            except urllib.error.HTTPError:
                pass
        threading.Thread(target=go, daemon=True).start()

    def writes(self):
        return [a for a in self.fake.requests if a["method"] == "POST"]

    def log(self):
        path = self.data / "spotify-log.jsonl"
        return [json.loads(z) for z in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def own_playlist(self, pid="P", name=None, **extra):
        p = {"id": pid, "name": name or self.PLAYLIST, "owner": {"id": ME}}
        p.update(extra)
        return p


class PlaylistTest(RunBase):
    def test_existing_playlist_on_page_3(self):
        self.classification(1)
        self.token()
        self.fake.playlists = [{"id": f"X{i}", "name": f"Other {i}", "owner": {"id": ME}} for i in range(3)]
        self.fake.playlists.append({"id": "FOREIGN", "name": PLAYLIST, "owner": {"id": "somebody-else"}})
        self.fake.playlists.append({"id": "MINE", "name": PLAYLIST, "owner": {"id": ME}})
        self.fake.items["MINE"] = []
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        pages = [a["query"]["offset"] for a in self.fake.calls("GET", "/me/playlists")]
        self.assertEqual(pages, ["0", "2", "4"])  # page 3 holds MINE; the foreign one before it does not win
        self.assertEqual(self.fake.calls("POST", "/me/playlists"), [])  # nothing created
        self.assertEqual(self.fake.items["MINE"], [sid(1)])
        self.assertEqual(json.loads((self.data / "playlist.json").read_text())["id"], "MINE")

    def test_missing_playlist_is_created_private(self):
        self.classification(2)
        self.token()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        created = self.fake.calls("POST", "/me/playlists")
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["body"]["name"], PLAYLIST)
        self.assertIs(created[0]["body"]["public"], False)
        self.assertIn("TikTok", created[0]["body"]["description"])
        new_id = self.fake.playlists[0]["id"]
        self.assertEqual(self.fake.items[new_id], [sid(1), sid(2)])
        self.assertEqual(json.loads((self.data / "playlist.json").read_text())["id"], new_id)
        # second run: the stored id is found, nothing new is created, nothing is added twice
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(len(self.fake.calls("POST", "/me/playlists")), 1)
        self.assertEqual(self.fake.items[new_id], [sid(1), sid(2)])
        self.assertIn("added 0, already in the playlist 2", self.out)

    def test_dedupe_against_playlist_over_several_pages(self):
        self.classification(5)
        self.token()
        self.fake.playlists = [self.own_playlist()]
        self.fake.items["P"] = [sid(2), sid(4), sid(99)]  # page 2 of the fake holds no. 99
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.items["P"], [sid(2), sid(4), sid(99), sid(1), sid(3), sid(5)])
        self.assertIn("added 3, already in the playlist 2", self.out)
        self.assertEqual(len(self.fake.calls("GET", "/playlists/P/items")), 2)

    def test_deprecated_track_key_is_understood(self):
        self.classification(2)
        self.token()
        self.fake.items_key = "track"
        self.fake.playlists = [self.own_playlist()]
        self.fake.items["P"] = [sid(1)]
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.items["P"], [sid(1), sid(2)])

    def test_batches_of_at_most_100(self):
        self.classification(250)
        self.token()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        batches = [len(a["body"]["uris"]) for a in self.fake.calls("POST") if a["path"].endswith("/items")]
        self.assertEqual(batches, [100, 100, 50])
        self.assertEqual(len(self.fake.items[self.fake.playlists[0]["id"]]), 250)
        self.assertIn("added 250", self.out)

    def test_dry_run_writes_nothing(self):
        self.classification(3)
        self.token()
        self.fake.playlists = [self.own_playlist()]
        self.fake.items["P"] = [sid(1)]
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertTrue(self.fake.requests, "with a token the dry run reads (GET only)")
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.fake.items["P"], [sid(1)])
        self.assertIn("DRY RUN", self.out)
        self.assertIn(f"Song 2 → {sid(2)}", self.out)
        self.assertNotIn(f"Song 1 → {sid(1)}", self.out)  # already in the playlist
        self.assertIn("Already in the playlist: 1. Would add: 2.", self.out)
        self.assertNotIn("Summary", self.out)  # "added 0" after "Would add: 1" would read like a failure

    def test_dry_run_without_playlist_creates_nothing(self):
        self.classification(1)
        self.token()
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.fake.playlists, [])
        self.assertIn("doesn't exist yet", self.out)

    def test_dry_run_without_login_needs_no_spotify(self):
        self.classification(2)
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertEqual(self.fake.requests, [])
        self.assertFalse((self.data / "spotify_token.json").exists())
        self.assertIn(f"Song 1 → {sid(1)}", self.out)
        self.assertIn("Not logged in to Spotify yet", self.out)

    def test_max_1_adds_exactly_one(self):
        self.classification(4)
        self.token()
        self.assertEqual(self.run_main("--apply", "--max", "1"), 0, self.err)
        adds = [a for a in self.fake.calls("POST") if a["path"].endswith("/items")]
        self.assertEqual([len(a["body"]["uris"]) for a in adds], [1])
        self.assertEqual(self.fake.items[self.fake.playlists[0]["id"]], [sid(1)])
        self.assertIn("added 1,", self.out)
        self.assertIn("held back by --max 3", self.out)

    def test_max_without_number(self):
        self.classification(1)
        self.assertEqual(self.run_main("--max"), 2)
        self.assertEqual(self.fake.requests, [])


class ErrorTest(RunBase):
    def prepare(self, n=1):
        self.classification(n)
        self.token()
        self.fake.playlists = [self.own_playlist()]
        self.fake.items["P"] = []

    def test_429_is_retried(self):
        self.prepare()
        answer = (429, {"Retry-After": "7"}, {"error": {"status": 429, "message": "limit"}})
        self.fake.queued[("POST", "/playlists/P/items")] = [answer, answer]
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.pauses, [7, 7])
        self.assertEqual(len(self.fake.calls("POST", "/playlists/P/items")), 3)
        self.assertEqual(self.fake.items["P"], [sid(1)])

    def test_429_gives_up_after_three_tries(self):
        self.prepare()
        self.fake.permanent[("POST", "/playlists/P/items")] = (429, {"Retry-After": "2"}, {"error": {"message": "limit"}})
        self.assertEqual(self.run_main("--apply"), 1)
        self.assertEqual(len(self.fake.calls("POST", "/playlists/P/items")), 3)
        self.assertEqual(self.pauses, [2, 2])
        self.assertIn("429", self.err)
        self.assertIn("added so far: 0", self.err)
        self.assertEqual(self.fake.items["P"], [])

    def test_401_renew_once_then_continue(self):
        self.prepare()
        self.fake.queued[("GET", "/me/playlists")] = [(401, {}, {"error": {"status": 401, "message": "expired"}})]
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        renewed = [a for a in self.fake.calls("POST", "/api/token") if a["body"]["grant_type"] == "refresh_token"]
        self.assertEqual(len(renewed), 1)
        self.assertEqual(self.fake.items["P"], [sid(1)])
        # the retry uses the new token
        auths = [a["auth"] for a in self.fake.calls("GET", "/me/playlists")]
        self.assertEqual(auths, ["Bearer ACCESS-TOKEN-SECRET-0", "Bearer ACCESS-TOKEN-SECRET-1"])
        saved = json.loads((self.data / "spotify_token.json").read_text())
        self.assertEqual(saved["access_token"], "ACCESS-TOKEN-SECRET-1")
        self.assertEqual(saved["refresh_token"], REFRESH)  # Spotify sent no new one: the old one stays

    def test_second_401_stops_cleanly(self):
        self.prepare()
        self.fake.permanent[("GET", "/me/playlists")] = (401, {}, {"error": {"status": 401, "message": "nope"}})
        self.assertEqual(self.run_main("--apply"), 1)
        renewed = [a for a in self.fake.calls("POST", "/api/token") if a["body"]["grant_type"] == "refresh_token"]
        self.assertEqual(len(renewed), 1)
        self.assertEqual(len(self.fake.calls("GET", "/me/playlists")), 2)
        self.assertIn("401", self.err)
        self.assertIn(f"{i18n.COMMAND} login", self.err)
        self.assertNotIn("Traceback", self.err)
        self.assertEqual(self.writes()[1:], [])  # only the token call, nothing written

    def test_expired_token_is_renewed_up_front(self):
        self.prepare()
        self.token(expires_at=1)
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(len(self.fake.calls("POST", "/api/token")), 1)
        self.assertEqual(self.fake.calls("GET", "/me/playlists")[0]["auth"], "Bearer ACCESS-TOKEN-SECRET-1")

    def test_renewal_fails_clear_message(self):
        self.prepare()
        self.token(expires_at=1)
        self.fake.queued[("POST", "/api/token")] = [
            (400, {}, {"error": "invalid_grant", "error_description": "Refresh token revoked"})]
        self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn(f"{i18n.COMMAND} login", self.err)
        self.assertIn("invalid_grant", self.err)

    def test_other_4xx_5xx_stops(self):
        for status in (403, 404, 500):
            with self.subTest(status=status):
                self.fake.requests.clear()
                self.prepare()
                self.fake.permanent[("GET", "/playlists/P/items")] = (
                    status, {}, {"error": {"status": status, "message": "broken"}})
                self.assertEqual(self.run_main("--apply"), 1)
                self.assertIn(f"HTTP {status}", self.err)
                self.assertEqual(len(self.fake.calls("GET", "/playlists/P/items")), 1)  # no retry
                self.assertEqual(self.writes(), [])


class LoginTest(RunBase):
    def test_pkce_s256_per_rfc_7636(self):
        # example from RFC 7636, appendix B
        self.assertEqual(sa.pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
                         "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")
        verifier, challenge = sa.pkce_pair()
        self.assertTrue(43 <= len(verifier) <= 128)
        self.assertRegex(verifier, r"^[A-Za-z0-9_.~-]+$")
        self.assertEqual(challenge, sa.pkce_challenge(verifier))
        self.assertNotIn("=", challenge)
        self.assertNotEqual(sa.pkce_pair()[0], verifier)

    def test_constants(self):
        self.assertEqual(sa.REDIRECT_PORT, 8766)
        self.assertEqual(sa.SCOPES, "playlist-read-private playlist-modify-private playlist-modify-public")

    def test_login_end_to_end(self):
        self.classification(1)  # no token: --apply logs in
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        auth = self.fake.calls("GET", "/authorize")[0]["query"]
        self.assertEqual(auth["response_type"], "code")
        self.assertEqual(auth["code_challenge_method"], "S256")
        self.assertEqual(auth["scope"], "playlist-read-private playlist-modify-private playlist-modify-public")
        self.assertEqual(auth["client_id"], CLIENT_ID)
        self.assertRegex(auth["redirect_uri"], r"^http://127\.0\.0\.1:\d+/callback$")
        exchange = [a for a in self.fake.calls("POST", "/api/token")
                    if a["body"]["grant_type"] == "authorization_code"][0]["body"]
        self.assertEqual(sa.pkce_challenge(exchange["code_verifier"]), auth["code_challenge"])  # the fake checks it too
        self.assertEqual(exchange["redirect_uri"], auth["redirect_uri"])
        self.assertNotIn("client_secret", exchange)
        # the login address (client id, state) is never printed
        for secret in (CLIENT_ID, auth["state"], auth["code_challenge"], "/authorize?"):
            self.assertNotIn(secret, self.out)
            self.assertNotIn(secret, self.err)
        saved = json.loads((self.data / "spotify_token.json").read_text())
        self.assertEqual(saved["refresh_token"], REFRESH)
        self.assertEqual(set(saved), {"access_token", "refresh_token", "expires_at", "scope"})
        self.assertEqual(self.fake.items[self.fake.playlists[0]["id"]], [sid(1)])

    def test_wrong_state_is_rejected(self):
        self.classification(1)
        self.fake.wrong_state = True
        self.assertEqual(self.run_main("--apply", login_timeout_s=2), 1)
        self.assertIn("No login within", self.err)
        self.assertRegex(self.err, r"redirects? with the wrong state")
        self.assertEqual(self.fake.calls("POST", "/api/token"), [])  # the code was never exchanged
        self.assertFalse((self.data / "spotify_token.json").exists())
        self.assertEqual(self.writes(), [])

    def test_wrong_state_first_then_right(self):
        """A foreign call with the wrong state does not abort the login."""
        self.classification(1)
        replies = []

        def browser(url):
            def go():
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
                foreign = q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": "FOREIGN-CODE", "state": "wrong"})
                try:
                    urllib.request.urlopen(foreign, timeout=10).read()
                except urllib.error.HTTPError as e:
                    replies.append(e.code)
                try:
                    urllib.request.urlopen(url, timeout=10).read()
                except urllib.error.HTTPError:
                    pass
            threading.Thread(target=go, daemon=True).start()

        self.assertEqual(self.run_main("--apply", open_browser=browser, login_timeout_s=10), 0, self.err)
        self.assertEqual(replies, [400])
        codes = [a["body"].get("code") for a in self.fake.calls("POST", "/api/token")]
        self.assertNotIn("FOREIGN-CODE", codes)
        self.assertEqual(self.fake.items[self.fake.playlists[0]["id"]], [sid(1)])

    def test_empty_connection_does_not_block_the_callback(self):
        """A connection without a request holds the server up for 5 s at most."""
        self.classification(1)

        def browser(url):
            def go():
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
                port = urllib.parse.urlsplit(q["redirect_uri"]).port
                s = socket.create_connection(("127.0.0.1", port))  # says nothing
                time.sleep(0.3)
                try:
                    urllib.request.urlopen(url, timeout=20).read()
                except urllib.error.HTTPError:
                    pass
                s.close()
            threading.Thread(target=go, daemon=True).start()

        start = time.time()
        self.assertEqual(self.run_main("--apply", open_browser=browser, login_timeout_s=15), 0, self.err)
        self.assertLess(time.time() - start, 12)

    def test_browser_does_not_open(self):
        self.classification(1)
        self.assertEqual(self.run_main("--login", open_browser=lambda url: False), 1)
        self.assertIn("Couldn't open a browser", self.err)

    def test_login_without_redirect_runs_into_the_timeout(self):
        self.classification(1)
        self.assertEqual(self.run_main("--login", open_browser=lambda url: None, login_timeout_s=1), 1)
        self.assertIn("No login within", self.err)

    def test_client_id_missing(self):
        self.classification(1)
        with mock.patch.dict(os.environ):
            os.environ.pop("SPOTIFY_CLIENT_ID")
            self.assertEqual(self.run_main("--login"), 1)
        self.assertIn("SPOTIFY_CLIENT_ID is missing", self.err)

    def test_client_id_from_env_file(self):
        env = Path(self.tmp.name) / "test.env"
        env.write_text('# comment\nSPOTIFY_CLIENT_ID="abc123"\n', encoding="utf-8")
        with mock.patch.dict(os.environ, {"TTS_ENV_FILE": str(env)}):
            os.environ.pop("SPOTIFY_CLIENT_ID")
            self.assertEqual(sa.read_client_id(), "abc123")

class FollowUpTest(RunBase):
    def test_no_empty_playlist_when_everything_was_added_before(self):
        """All songs are in added.json, the playlist is missing -> no new empty playlist."""
        self.classification(1)
        self.token()
        (self.data / "added.json").write_text(json.dumps({sid(1): {"time": "2026-12-05T18:00:00", "music_id": "1"}}),
                                              encoding="utf-8")
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.calls("POST", "/me/playlists"), [])
        self.assertEqual(self.writes(), [])

    def test_callback_server_does_not_share_the_port(self):
        server = sa._callback_server(0)
        try:
            self.assertFalse(server.allow_reuse_address)
        finally:
            server.server_close()

    def test_busy_callback_port_clear_message(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        try:
            with self.assertRaises(sa.SpotifyError) as ctx:
                sa._callback_server(s.getsockname()[1])
            self.assertIn("is in use", str(ctx.exception))
        finally:
            s.close()

    def test_long_token_past_character_200_is_masked(self):
        """Mask first, then shorten - also a token that reaches past character 200."""
        sp = sa.Spotify(self.data)
        sp.token = {"access_token": "T" * 300, "refresh_token": "R" * 40}
        text = sp.scrub("x" * 150 + "T" * 300)
        self.assertNotIn("T" * 10, text)
        self.assertLessEqual(len(text), 200)


class TokenPathTest(unittest.TestCase):
    """The real token lives in the per-user folder, not in the repository."""

    def test_repository_data_maps_to_user_state_dir(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"TTS_STATE_DIR": t}):
            place = sa.token_path(paths.ROOT / "data")
            self.assertEqual(place, paths.user_state_dir() / "spotify_token.json")
            self.assertEqual(place, Path(t) / "spotify_token.json")
            self.assertFalse(place.resolve().is_relative_to(paths.ROOT.resolve()), "token must not be in the repository")

    def test_other_data_stays(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(sa.token_path(Path(t)), Path(t) / "spotify_token.json")

    def test_user_state_dir_per_platform(self):
        """Without TTS_STATE_DIR: %LOCALAPPDATA% on Windows, ~/Library/Application Support on macOS, else
        $XDG_STATE_HOME or ~/.local/state (os.name, sys.platform and the environment are patched in the module)."""
        home = Path(tempfile.gettempdir()) / "tts-fake-home"
        local = Path(tempfile.gettempdir()) / "tts-fake-local"
        xdg = Path(tempfile.gettempdir()) / "tts-fake-xdg"
        cases = [
            ("nt", "win32", {"LOCALAPPDATA": str(local)}, local / paths.APP),
            ("posix", "darwin", {}, home / "Library" / "Application Support" / paths.APP),
            ("posix", "linux", {"XDG_STATE_HOME": str(xdg)}, xdg / paths.APP),
            ("posix", "linux", {}, home / ".local" / "state" / paths.APP),
        ]
        for name, platform, env, expected in cases:
            with self.subTest(os=name, platform=platform, env=sorted(env)):
                fake_os = types.SimpleNamespace(name=name, environ=dict(env))
                fake_sys = types.SimpleNamespace(platform=platform)
                with mock.patch.object(paths, "os", fake_os), mock.patch.object(paths, "sys", fake_sys), \
                        mock.patch.object(Path, "home", return_value=home):
                    self.assertEqual(paths.user_state_dir(), expected)


class NoTokenInOutputTest(RunBase):
    def test_no_connection_without_secret(self):
        self.classification(1)
        self.token()
        self.assertEqual(self.run_main("--apply", api_url="http://127.0.0.1:1"), 1)
        self.assertIn("No connection", self.err)
        self.assertNotIn("Traceback", self.err)

    def check_clean(self, extra=()):
        secret = {"ACCESS-TOKEN-SECRET-0", "ACCESS-TOKEN-SECRET-1", "ACCESS-TOKEN-SECRET-2", REFRESH, CODE, *extra}
        verifier = [a["body"].get("code_verifier") for a in self.fake.calls("POST", "/api/token")]
        secret |= {v for v in verifier if v}
        log_text = (self.data / "spotify-log.jsonl").read_text(encoding="utf-8")
        for s in secret:
            self.assertNotIn(s, log_text)
            self.assertNotIn(s, self.out)
            self.assertNotIn(s, self.err)
        return log_text

    def test_full_run_with_login_429_and_401(self):
        self.classification(3)
        self.fake.playlists = [self.own_playlist()]
        self.fake.items["P"] = []
        self.fake.queued[("GET", "/me/playlists")] = [(401, {}, {"error": {"message": "x"}})]
        self.fake.queued[("POST", "/playlists/P/items")] = [(429, {"Retry-After": "1"}, {"error": {"message": "x"}})]
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.items["P"], [sid(1), sid(2), sid(3)])
        log_text = self.check_clean()
        lines = self.log()
        # one line per HTTP call of ours: all calls of the fake except the browser's /authorize
        expected = [a for a in self.fake.requests if a["path"] != "/authorize"]
        self.assertEqual(len(lines), len(expected))
        for z in lines:
            self.assertEqual(set(z), {"time", "method", "path", "status", "count"})
            self.assertNotIn("?", z["path"])
            self.assertIsInstance(z["status"], int)
        self.assertIn("401", [str(z["status"]) for z in lines])
        self.assertIn(429, [z["status"] for z in lines])
        adds = [z for z in lines if z["method"] == "POST" and z["path"].endswith("/items")]
        self.assertEqual([z["count"] for z in adds], [3, 3])
        self.assertNotIn("Bearer", log_text)

    def test_spotify_error_message_with_token_is_scrubbed(self):
        self.classification(1)
        self.token()
        self.fake.playlists = [self.own_playlist()]
        self.fake.items["P"] = []
        # Spotify (played evil here) repeats the token in the error message
        self.fake.permanent[("POST", "/playlists/P/items")] = (
            403, {}, {"error": {"status": 403, "message": "Bad token ACCESS-TOKEN-SECRET-0 and " + REFRESH}})
        self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("HTTP 403", self.err)
        self.assertIn("***", self.err)
        self.check_clean()

    def test_failed_exchange_does_not_name_the_code(self):
        self.classification(1)
        self.fake.queued[("POST", "/api/token")] = [(400, {}, {"error": "invalid_grant", "error_description": CODE})]
        self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("invalid_grant", self.err)
        self.check_clean()


class ArgumentsTest(RunBase):
    def reject(self, *argv, text):
        self.fake.requests.clear()
        self.assertEqual(self.run_main(*argv), 2, argv)
        self.assertIn(text, self.err, argv)
        self.assertNotIn("Traceback", self.err)
        self.assertEqual(self.fake.requests, [], argv)  # nothing was touched
        self.assertEqual(self.out, "", argv)

    def test_unknown_arguments_exit_2(self):
        self.classification(2)
        self.token()
        for argv in (("--foo",), ("--apply", "--max1"), ("--apply", "-m", "1"), ("--appl",),
                     ("apply",), ("--apply", "--max", "1", "--extra")):
            with self.subTest(argv=argv):
                self.reject(*argv, text="Unknown arguments")

    def test_max_only_whole_number_from_1(self):
        self.classification(2)
        self.token()
        for value in ("0", "-1", "x", "1.5", ""):
            with self.subTest(value=value):
                self.reject("--apply", "--max", value, text="--max needs a whole number from 1 up")
            with self.subTest(value=value, form="equals"):
                self.reject("--apply", f"--max={value}", text="--max needs a whole number from 1 up")
        self.reject("--apply", "--max", text="--max needs a whole number from 1 up")
        self.assertEqual(self.fake.playlists, [])

    def test_max_1_with_space_and_with_equals_sign(self):
        for form in (("--max", "1"), ("--max=1",)):
            with self.subTest(form=form):
                self.fake.requests.clear()
                self.fake.playlists.clear()
                self.fake.items.clear()
                self.classification(4)
                self.token()
                self.assertEqual(self.run_main("--apply", *form), 0, self.err)
                self.assertEqual(self.fake.items[self.fake.playlists[0]["id"]], [sid(1)])
                (self.data / "added.json").unlink()

    def test_login_and_apply_stay(self):
        self.classification(1)
        self.assertEqual(self.run_main("--login"), 0, self.err)
        self.assertTrue((self.data / "spotify_token.json").exists())
        self.assertEqual(self.run_main("--apply"), 0, self.err)


class OutputEncodingTest(unittest.TestCase):
    def test_arrow_with_redirected_output_and_cp1252(self):
        with tempfile.TemporaryDirectory() as t:
            data = Path(t) / "data"
            data.mkdir()
            (data / "classification.json").write_text(json.dumps([entry("1", "exact", sid(1), "Song ä")]),
                                                      encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if k not in ("SPOTIFY_CLIENT_ID", "PYTHONUTF8")}
            env.update({"PYTHONIOENCODING": "cp1252", "TTS_DATA_DIR": str(data), "TTS_LANG": "en",
                        "TTS_ENV_FILE": str(Path(t) / "none.env"), "TTS_STATE_DIR": str(Path(t) / "state")})
            r = subprocess.run([sys.executable, "-m", "tiktok_to_spotify.spotify_add"], env=env, cwd=str(paths.ROOT),
                               capture_output=True, timeout=60)
            output = r.stdout.decode("utf-8")
            self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
            self.assertIn(f"Song ä → {sid(1)}", output)
            self.assertNotIn(b"Traceback", r.stderr)


class PlaylistChoiceTest(RunBase):
    def prepare(self, playlists):
        self.classification(1)
        self.token()
        self.fake.playlists = playlists
        for p in playlists:
            self.fake.items[p["id"]] = []

    def pl(self, pid, collaborative=False, owner=ME):
        return {"id": pid, "name": PLAYLIST, "owner": {"id": owner}, "collaborative": collaborative}

    def test_collaborative_is_passed_over(self):
        self.prepare([self.pl("SHARED", True), self.pl("NORMAL")])
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.items["NORMAL"], [sid(1)])
        self.assertEqual(self.fake.items["SHARED"], [])
        self.assertEqual(self.fake.calls("POST", "/me/playlists"), [])
        self.assertIn("1 collaborative playlist", self.out)
        self.assertNotIn("Warning", self.out)

    def test_several_matching_warns_with_count(self):
        self.prepare([self.pl("FIRST"), self.pl("SECOND"), self.pl("THIRD")])
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.items["FIRST"], [sid(1)])
        self.assertEqual(self.fake.items["SECOND"], [])
        self.assertIn("Warning: you have 3 playlists of your own", self.out)

    def test_only_collaborative_creates_a_new_one(self):
        self.prepare([self.pl("SHARED", True)])
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(len(self.fake.calls("POST", "/me/playlists")), 1)
        new = [p for p in self.fake.playlists if p["id"] != "SHARED"][0]["id"]
        self.assertEqual(self.fake.items[new], [sid(1)])
        self.assertEqual(self.fake.items["SHARED"], [])

    def test_stored_collaborative_playlist_does_not_count(self):
        self.prepare([self.pl("SHARED", True), self.pl("NORMAL")])
        (self.data / "playlist.json").write_text(json.dumps({"id": "SHARED"}), encoding="utf-8")
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.items["NORMAL"], [sid(1)])

    def test_foreign_playlist_still_does_not_count(self):
        self.prepare([self.pl("FOREIGN", owner="somebody")])
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.items["FOREIGN"], [])
        self.assertEqual(len(self.fake.calls("POST", "/me/playlists")), 1)


class PlaylistNameTest(RunBase):
    """--playlist picks the playlist by name; without it the stored playlist stays in use, even when renamed."""

    def stored(self):
        return json.loads((self.data / "playlist.json").read_text(encoding="utf-8"))

    def test_other_name_never_writes_into_the_stored_playlist(self):
        self.classification(1)
        self.token()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        first = self.stored()["id"]
        self.assertEqual(self.fake.items[first], [sid(1)])
        self.classification(2)
        self.assertEqual(self.run_main("--apply", "--playlist", "Road trip"), 0, self.err)
        created = self.fake.calls("POST", "/me/playlists")
        self.assertEqual([c["body"]["name"] for c in created], [PLAYLIST, "Road trip"])
        self.assertEqual(self.fake.items[first], [sid(1)], "the first playlist got songs meant for another one")
        self.assertEqual(self.stored()["name"], "Road trip")
        second = self.stored()["id"]
        self.assertNotEqual(second, first)
        self.assertIn(f"Created the playlist “Road trip”", self.out)
        # no --playlist: the last one used stays the target, nothing new is created
        self.classification(3)
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(len(self.fake.calls("POST", "/me/playlists")), 2)
        self.assertEqual(self.fake.items[first], [sid(1)])
        self.assertIn(sid(3), self.fake.items[second])

    def test_stored_playlist_renamed_in_spotify_is_still_used_under_its_new_name(self):
        self.classification(1)
        self.token()
        self.fake.playlists = [self.own_playlist("P", name="Renamed in Spotify")]
        self.fake.items["P"] = []
        (self.data / "playlist.json").write_text(json.dumps({"id": "P", "name": PLAYLIST}), encoding="utf-8")
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.items["P"], [sid(1)])
        self.assertEqual(self.fake.calls("POST", "/me/playlists"), [])
        self.assertEqual(self.stored(), {"id": "P", "name": "Renamed in Spotify"})

    def test_without_login_the_question_names_the_stored_playlist(self):
        # finding 2.1: the dry run could not look the playlist up, but the write goes to the stored one
        self.classification(1)
        (self.data / "playlist.json").write_text(json.dumps({"id": "P", "name": "Road trip"}), encoding="utf-8")
        summary = {}
        self.assertEqual(self.run_main(summary=summary), 0, self.err)
        self.assertEqual(summary["playlist"], "Road trip")
        self.assertEqual(self.fake.requests, [])

    def test_hint_after_the_dry_run_keeps_playlist_and_max(self):
        # finding 2.2: copying the hint must write where the dry run said
        self.classification(3)
        self.token()
        self.assertEqual(self.run_main("--playlist", "Road trip", "--max", "2"), 0, self.err)
        hint = [line for line in self.out.splitlines() if "add --apply" in line]
        self.assertEqual(len(hint), 1, self.out)
        self.assertIn(f"{i18n.COMMAND} add --apply --playlist ", hint[0])
        self.assertIn("Road trip", hint[0])
        self.assertTrue(hint[0].endswith(" --max 2"), hint[0])
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertIn(f"{i18n.COMMAND} add --apply   (to try a single song first, add --max 1)", self.out)
        self.assertNotIn("--playlist", self.out)

    def test_a_new_playlist_gets_the_songs_added_to_another_one(self):
        # finding 2.3: added.json remembers the playlist; another playlist is not "did you remove it?"
        self.classification(2)
        self.token()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        first = self.stored()["id"]
        self.assertEqual(self.run_main("--apply", "--playlist", "Road trip"), 0, self.err)
        second = self.stored()["id"]
        self.assertEqual(self.fake.items[second], [sid(1), sid(2)])
        self.assertNotIn("did you remove it", self.out)
        added = json.loads((self.data / "added.json").read_text(encoding="utf-8"))
        self.assertEqual(added[sid(1)]["playlists"], sorted([first, second]))
        # removing a song from the new playlist keeps it out of that playlist
        self.fake.items[second].remove(sid(1))
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.items[second], [sid(2)])
        self.assertIn("“Song 1”: added before, but no longer in the playlist (did you remove it?)", self.out)
        self.assertEqual(self.fake.items[first], [sid(1), sid(2)])

    def test_dry_run_does_not_change_the_stored_playlist(self):
        # finding 2.4
        self.classification(1)
        self.token()
        self.fake.playlists = [self.own_playlist("P"), self.own_playlist("X", name="Road trip")]
        self.fake.items["P"], self.fake.items["X"] = [], []
        (self.data / "playlist.json").write_text(json.dumps({"id": "P", "name": PLAYLIST}), encoding="utf-8")
        self.assertEqual(self.run_main("--playlist", "Road trip"), 0, self.err)
        self.assertEqual(self.stored(), {"id": "P", "name": PLAYLIST})

    def test_playlist_name_never_picks_a_renamed_stored_playlist(self):
        # finding 2.5: the stored playlist was renamed in Spotify, another one carries the asked-for name
        self.classification(1)
        self.token()
        self.fake.playlists = [self.own_playlist("STORED", name="Renamed"), self.own_playlist("X", name="Road trip")]
        self.fake.items["STORED"], self.fake.items["X"] = [], []
        (self.data / "playlist.json").write_text(json.dumps({"id": "STORED", "name": "Road trip"}), encoding="utf-8")
        self.assertEqual(self.run_main("--apply", "--playlist", "Road trip"), 0, self.err)
        self.assertEqual(self.fake.items["X"], [sid(1)])
        self.assertEqual(self.fake.items["STORED"], [])

    def test_apply_writes_only_the_songs_the_user_said_yes_to(self):
        # round 3 N1: the interactive yes covers the listed songs, nothing found later
        self.classification(3)
        self.token()
        self.fake.playlists = [self.own_playlist("P")]
        self.fake.items["P"] = []
        self.assertEqual(self.run_main("--apply", only={sid(2)}), 0, self.err)
        self.assertEqual(self.fake.items["P"], [sid(2)])

    def test_without_login_the_dry_run_shows_an_upper_bound(self):
        # round 3 N1: the stored playlist may be gone; without a login nothing is promised as "won't be added"
        self.classification(3)
        added = {sid(i): {"time": TIME, "music_id": str(i), "playlists": ["P"]} for i in (1, 2)}
        (self.data / "added.json").write_text(json.dumps(added), encoding="utf-8")
        (self.data / "playlist.json").write_text(json.dumps({"id": "P", "name": "Road trip"}), encoding="utf-8")
        summary = {}
        self.assertEqual(self.run_main(summary=summary), 0, self.err)
        self.assertEqual(summary["new"], 3)
        self.assertEqual(summary["ids"], [sid(1), sid(2), sid(3)])
        self.assertNotIn("won't be added again", self.out)

    def test_hint_without_a_safe_quoting_names_no_command(self):
        # round 3 N2: "$" survives no quoting in PowerShell, "%" none in cmd
        self.classification(1)
        self.token()
        with mock.patch.object(sa, "COMMAND", ".\\tiktok-to-spotify.cmd"):
            self.assertEqual(self.run_main("--playlist", "A$AP mix"), 0, self.err)
            self.assertIn("To add them, run the same command again with --apply.", self.out)
            self.assertNotIn("add --apply --playlist", self.out)
            self.assertEqual(sa._shell_arg("Road trip"), '"Road trip"')
            for name in ("A$AP", "100%", "say \"hi\"", "wow!", "back\\"):
                self.assertIsNone(sa._shell_arg(name), name)
        with mock.patch.object(sa, "COMMAND", "./tiktok-to-spotify"):
            self.assertEqual(sa._shell_arg("A$AP mix"), "'A$AP mix'")

    def test_same_name_as_stored_keeps_the_stored_id(self):
        self.classification(1)
        self.token()
        self.fake.playlists = [self.own_playlist("OLD", name="Road trip"), self.own_playlist("STORED", name="Road trip")]
        self.fake.items["OLD"], self.fake.items["STORED"] = [], []
        (self.data / "playlist.json").write_text(json.dumps({"id": "STORED", "name": "Road trip"}), encoding="utf-8")
        self.assertEqual(self.run_main("--apply", "--playlist", "Road trip"), 0, self.err)
        self.assertEqual(self.fake.items["STORED"], [sid(1)])
        self.assertEqual(self.fake.items["OLD"], [])


class MessageTest(RunBase):
    def test_created_says_who_can_open_it(self):
        # public:false only keeps it off the profile; anyone with the link can still open it
        self.classification(1)
        self.token()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertIn(f"Created the playlist “{PLAYLIST}”. Anyone with its link can open it", self.out)
        self.assertIn("“Make private”", self.out)
        self.assertNotIn("also shows it on your profile", self.out)

    def test_spotify_creates_it_public_anyway_says_so_and_names_the_button(self):
        # Live 2026-12-06: POST /me/playlists with "public": false came back as public=True; a PUT changed nothing.
        self.fake.always_public = True
        self.classification(1)
        self.token()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertIn("Spotify also shows it on your profile, although the tool asked it not to", self.out)
        self.assertIn("“Make private”", self.out)
        # second run creates nothing and does not repeat the warning
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertNotIn("also shows it on your profile", self.out)

    def test_dry_run_without_playlist_says_so_too(self):
        self.classification(1)
        self.token()
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertIn(f"The playlist “{PLAYLIST}” doesn't exist yet; it will be created when you add the songs.", self.out)
        self.assertNotIn("private", self.out)


class InvalidIdTest(RunBase):
    def test_invalid_id_is_reported_with_title(self):
        classification = [entry("1", "exact", "broken", "Song One"), entry("2", "exact", sid(2) + "\n", "Song Two"),
                          entry("3", "exact", sid(3), "Song Three")]
        messages = []
        tracks, skipped = sa.choose_tracks(classification, {}, messages)
        self.assertEqual([t["music_id"] for t in tracks], ["3"])
        self.assertEqual(skipped["invalid_id"], 2)
        self.assertEqual(len(messages), 2)
        self.assertIn("“Song One”", messages[0])
        self.assertIn("“Song Two”", messages[1])  # an id with a trailing line break is not valid
        # in a run it shows in the terminal
        (self.data / "classification.json").write_text(json.dumps(classification), encoding="utf-8")
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertIn("Skipped: “Song One” has no valid Spotify track ID", self.out)

    def test_400_in_a_batch_is_retried_one_by_one(self):
        self.classification(4)
        self.token()
        self.fake.invalid = {sid(2)}
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        pid = self.fake.playlists[0]["id"]
        self.assertEqual(self.fake.items[pid], [sid(1), sid(3), sid(4)])
        self.assertEqual(len(self.fake.calls("POST", f"/playlists/{pid}/items")), 5)  # 1 batch + 4 single
        self.assertIn("“Song 2”: can't be added", self.out)
        self.assertIn("added 3,", self.out)
        self.assertIn("rejected by Spotify 1", self.out)
        added = json.loads((self.data / "added.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(added), [sid(1), sid(3), sid(4)])

    def test_400_on_a_single_song_without_retry(self):
        self.classification(1)
        self.token()
        self.fake.invalid = {sid(1)}
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        pid = self.fake.playlists[0]["id"]
        self.assertEqual(len(self.fake.calls("POST", f"/playlists/{pid}/items")), 1)
        self.assertIn("can't be added", self.out)
        self.assertFalse((self.data / "added.json").exists())

    def test_other_error_while_retrying_one_by_one_stops(self):
        self.classification(3)
        self.token()
        self.fake.playlists = [self.own_playlist()]
        self.fake.items["P"] = []
        error = {"error": {"status": 400, "message": "x"}}
        self.fake.queued[("POST", "/playlists/P/items")] = [(400, {}, error), (201, {}, {"snapshot_id": "s"}),
                                                            (403, {}, {"error": {"message": "no"}})]
        self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("HTTP 403", self.err)
        self.assertIn("added so far: 1", self.err)
        added = json.loads((self.data / "added.json").read_text(encoding="utf-8"))
        self.assertEqual(list(added), [sid(1)])  # the single one that worked is remembered


class AddedTest(RunBase):
    def test_removed_song_is_not_added_again(self):
        self.classification(3)
        self.token()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        pid = self.fake.playlists[0]["id"]
        added = json.loads((self.data / "added.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(added), [sid(1), sid(2), sid(3)])
        self.assertEqual(added[sid(2)]["music_id"], "2")
        self.assertRegex(added[sid(2)]["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d{4}$")
        self.assertEqual([p.name for p in self.data.glob("*.tmp")], [], "atomic: no temp leftovers")
        self.fake.items[pid].remove(sid(2))  # the user removes the song in Spotify
        self.fake.requests.clear()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual(self.fake.calls("POST", f"/playlists/{pid}/items"), [])
        self.assertEqual(self.fake.items[pid], [sid(1), sid(3)])
        self.assertIn("“Song 2”: added before, but no longer in the playlist (did you remove it?)", self.out)
        self.assertIn("added 0, already in the playlist 2", self.out)
        self.assertIn("added before and removed from the playlist 1", self.out)

    def test_max_counts_only_really_new_ones(self):
        self.classification(3)
        self.token()
        (self.data / "added.json").write_text(json.dumps({sid(1): {"time": TIME, "music_id": "1"}}), encoding="utf-8")
        self.assertEqual(self.run_main("--apply", "--max", "1"), 0, self.err)
        self.assertEqual(self.fake.items[self.fake.playlists[0]["id"]], [sid(2)])

    def test_dry_run_without_login_says_unchecked_and_writes_nothing(self):
        self.classification(2)
        before = json.dumps({sid(1): {"time": TIME, "music_id": "1"}})
        (self.data / "added.json").write_text(before, encoding="utf-8")
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertIn("“Song 1”: added before (playlist not checked in the dry run)", self.out)
        self.assertNotIn(f"Song 1 → {sid(1)}", self.out)
        self.assertEqual((self.data / "added.json").read_text(encoding="utf-8"), before)

    def test_broken_file_stops_before_any_call(self):
        self.classification(1)
        self.token()
        for content in ("{broken", "[1, 2]"):
            with self.subTest(content=content):
                (self.data / "added.json").write_text(content, encoding="utf-8")
                self.assertEqual(self.run_main("--apply"), 1)
                self.assertIn("added.json in your data folder can't be read", self.err)
                self.assertNotIn("Traceback", self.err)
                self.assertEqual(self.fake.requests, [])

    def test_error_mid_run_remembers_the_finished_batches(self):
        self.classification(150)
        self.token()
        self.fake.playlists = [self.own_playlist()]
        self.fake.items["P"] = []
        self.fake.queued[("POST", "/playlists/P/items")] = [(201, {}, {"snapshot_id": "s"}),
                                                            (403, {}, {"error": {"message": "no"}})]
        self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("added so far: 100", self.err)
        self.assertEqual(len(json.loads((self.data / "added.json").read_text(encoding="utf-8"))), 100)


class SafetyNetTest(RunBase):
    def test_unexpected_error_without_traceback_and_without_token(self):
        self.classification(1)
        self.token()
        for error, expected in ((RuntimeError("broke ACCESS-TOKEN-SECRET-0 and " + REFRESH),
                                 "Error: RuntimeError: broke *** and ***"),
                                (PermissionError("no access"), "Error: PermissionError: no access")):
            with self.subTest(error=error), mock.patch.object(sa.Spotify, "find_playlist", side_effect=error):
                self.assertEqual(self.run_main("--apply"), 1)
                self.assertIn(expected, self.err)
                self.assertNotIn("Traceback", self.err)
                self.assertNotIn("SECRET", self.err)

    def test_broken_token_file_without_traceback(self):
        self.classification(1)
        (self.data / "spotify_token.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("Error: JSONDecodeError:", self.err)
        self.assertNotIn("Traceback", self.err)

    def test_ctrl_c(self):
        self.classification(1)
        self.token()
        with mock.patch.object(sa.Spotify, "find_playlist", side_effect=KeyboardInterrupt):
            self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("Canceled", self.err)
        self.assertNotIn("Traceback", self.err)


class ControlCharTest(RunBase):
    def test_clean(self):
        self.assertEqual(sa._clean("A\x1b]52;c;QUJD\x07B\x9bC\x00D\x7fE"), "A]52;c;QUJDBCDE")
        self.assertEqual(sa._clean("a\tb\nc\rd e"), "a b c d e")
        self.assertEqual(sa._clean("Ünïcode → ok"), "Ünïcode → ok")

    def test_title_in_terminal_without_control_characters(self):
        evil = "Song\x1b]52;c;QUJD\x07 \x9b31m!"
        (self.data / "classification.json").write_text(json.dumps([
            entry("1", "exact", sid(1), evil), entry("2", "exact", "broken", evil)]), encoding="utf-8")
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertEqual([z for z in self.out if ord(z) < 32 and z != "\n"], [])
        self.assertEqual([z for z in self.out if 0x7f <= ord(z) <= 0x9f], [])
        self.assertIn(f"Song]52;c;QUJD 31m! → {sid(1)}", self.out)
        self.assertIn("Skipped: “Song]52;c;QUJD 31m!”", self.out)


class GermanTest(RunBase):
    """The same scenarios with German messages (TTS_LANG, set_language and --lang); the base class resets the language."""
    PLAYLIST = "TikTok Favoriten"

    def test_dry_run_without_login_in_german(self):
        i18n.set_language("de")
        self.classification(2)
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertIn("PROBELAUF", self.out)
        self.assertIn(f"Song 1 → {sid(1)}", self.out)
        self.assertIn("Noch nicht bei Spotify angemeldet", self.out)
        self.assertEqual(self.fake.requests, [])

    def test_apply_twice_in_german(self):
        i18n.set_language("de")
        self.classification(2)
        self.token()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        created = self.fake.calls("POST", "/me/playlists")
        self.assertEqual(created[0]["body"]["name"], "TikTok Favoriten")
        self.assertIn("Playlist „TikTok Favoriten“ angelegt. Wer den Link hat, kann sie öffnen", self.out)
        self.assertNotIn("Spotify zeigt sie außerdem", self.out)
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertIn("hinzugefügt 0, schon in der Playlist 2", self.out)

    def test_public_hint_in_german(self):
        i18n.set_language("de")
        self.fake.always_public = True
        self.classification(1)
        self.token()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertIn("Spotify zeigt sie außerdem in deinem Profil", self.out)
        self.assertIn("„Auf privat umstellen“", self.out)

    def test_language_from_environment(self):
        i18n.set_language(None)
        self.classification(1)
        with mock.patch.dict(os.environ, {"TTS_LANG": "de"}):
            self.assertEqual(self.run_main("--foo"), 2)
            self.assertIn("Unbekannte Argumente", self.err)
            self.assertEqual(self.run_main(), 0, self.err)
            self.assertIn("PROBELAUF", self.out)

    def test_lang_flag_beats_the_default_and_errors_are_german(self):
        self.classification(1)
        self.token()
        self.assertEqual(self.run_main("--lang", "de", "--max", "0"), 2)
        self.assertIn("--max braucht eine ganze Zahl ab 1", self.err)
        self.assertEqual(self.run_main("--lang", "xx"), 2)
        self.assertEqual(self.run_main("--lang", "de"), 0, self.err)
        self.assertIn("PROBELAUF", self.out)

    def test_unexpected_error_and_ctrl_c_in_german(self):
        i18n.set_language("de")
        self.classification(1)
        self.token()
        with mock.patch.object(sa.Spotify, "find_playlist", side_effect=RuntimeError("kaputt " + REFRESH)):
            self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("Fehler: RuntimeError: kaputt ***", self.err)
        with mock.patch.object(sa.Spotify, "find_playlist", side_effect=KeyboardInterrupt):
            self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("Abgebrochen", self.err)


if __name__ == "__main__":
    unittest.main()
