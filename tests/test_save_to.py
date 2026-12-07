"""Where matched songs go (SAVE_TO in .env): Liked Songs (default), a playlist, or just show them.

Everything runs against the local fake of Spotify (fake_spotify.py); nothing real is contacted.
"""
import contextlib
import io
import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_setup_wizard
from fake_spotify import CLIENT_ID, REFRESH, FakeSpotify
from test_cli import Base as CliBase  # no tests of its own (pytest collects imported TestCase classes)
from test_setup_wizard import HEX
from test_spotify_add import TIME, RunBase, decision, entry, sid

from tiktok_to_spotify import cli, i18n, setup_wizard
from tiktok_to_spotify import review_page as page
from tiktok_to_spotify import spotify_add as sa

LIBRARY = "user-library-read user-library-modify"
PLAYLIST_SCOPES = "playlist-read-private playlist-modify-private playlist-modify-public"


def library_calls(fake, method=None, path=None):
    return [c for c in fake.calls(method, path) if c["path"].startswith("/me/library")]


def uris(call):
    return call["query"]["uris"].split(",")


# ---------------------------------------------------------------- the fake's library endpoints

class FakeLibraryTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSpotify()
        self.addCleanup(self.fake.stop)

    def call(self, method, path, ids):
        query = "uris=" + ",".join(f"spotify:track:{s}" for s in ids)
        req = urllib.request.Request(f"{self.fake.url}{path}?{query}", method=method,
                                     headers={"Authorization": "Bearer X"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = r.read()
                return r.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_put_contains_delete_and_the_limit_of_40(self):
        self.assertEqual(self.call("PUT", "/me/library", [sid(1), sid(2)])[0], 200)
        self.assertEqual(self.call("GET", "/me/library/contains", [sid(1), sid(3)]), (200, [True, False]))
        self.assertEqual(self.call("DELETE", "/me/library", [sid(1)])[0], 200)
        self.assertEqual(self.fake.liked, [sid(2)])
        self.assertEqual(self.call("PUT", "/me/library", [sid(n) for n in range(41)])[0], 400)
        self.assertEqual(self.call("GET", "/me/library/contains", [sid(n) for n in range(41)])[0], 400)


# ---------------------------------------------------------------- add: Liked Songs

class LikedTest(RunBase):
    SAVE_TO = "liked"

    def token(self, access="ACCESS-TOKEN-SECRET-0", expires_at=None, scope=LIBRARY):
        value = {"access_token": access, "refresh_token": REFRESH, "expires_at": expires_at or 9e12}
        if scope is not None:
            value["scope"] = scope
        (self.data / "spotify_token.json").write_text(json.dumps(value), encoding="utf-8")

    def added(self):
        return json.loads((self.data / "added.json").read_text(encoding="utf-8"))

    def test_missing_key_means_liked(self):
        self.env_file.write_text("SPOTIFY_CLIENT_ID=\n", encoding="utf-8")
        self.assertEqual(sa.read_save_to(), "liked")
        self.env_file.write_text("SAVE_TO=show\n", encoding="utf-8")
        self.assertEqual(sa.read_save_to(), "show")

    def test_login_asks_for_the_library_scopes_and_keeps_them_after_a_refresh(self):
        self.classification(1)
        self.assertEqual(self.run_main("--login"), 0, self.err)
        auth = self.fake.calls("GET", "/authorize")[0]["query"]
        self.assertEqual(auth["scope"], LIBRARY)
        saved = json.loads((self.data / "spotify_token.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["scope"], LIBRARY)
        saved["expires_at"] = 0  # expired: the dry run renews it; the refresh answer carries no scope
        (self.data / "spotify_token.json").write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(self.run_main(), 0, self.err)
        renewed = json.loads((self.data / "spotify_token.json").read_text(encoding="utf-8"))
        self.assertEqual(renewed["scope"], LIBRARY)

    def test_the_login_scopes_follow_the_setting(self):
        self.classification(1)
        for save_to, scope in (("liked", LIBRARY), ("playlist", PLAYLIST_SCOPES), ("liked", LIBRARY)):
            self.env_file.write_text(f"SAVE_TO={save_to}\n", encoding="utf-8")
            self.assertEqual(self.run_main("--login"), 0, self.err)
            self.assertEqual(self.fake.calls("GET", "/authorize")[-1]["query"]["scope"], scope)

    def test_apply_saves_41_songs_in_two_calls_and_remembers_them_as_liked(self):
        self.classification(41)
        self.token()
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        puts = library_calls(self.fake, "PUT", "/me/library")
        self.assertEqual([len(uris(c)) for c in puts], [40, 1])
        self.assertEqual(puts[0]["body"], None)  # the URIs go in the query (see Spotify._library)
        self.assertEqual([len(uris(c)) for c in library_calls(self.fake, "GET", "/me/library/contains")], [40, 1])
        self.assertEqual(sorted(self.fake.liked), [sid(n) for n in range(1, 42)])
        self.assertEqual(self.fake.calls("POST"), [])  # no playlist anywhere
        self.assertEqual({e["playlists"][0] for e in self.added().values()}, {"liked"})
        self.assertIn("added 41, already in your Liked Songs 0", self.out)
        self.assertFalse((self.data / "playlist.json").exists())

    def test_songs_already_liked_are_reported_and_not_counted(self):
        self.classification(3)
        self.token()
        self.fake.liked = [sid(2)]
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertIn("Already in your Liked Songs: 1. Would add: 2.", self.out)
        self.assertNotIn(f"Song 2 → {sid(2)}", self.out)
        self.assertEqual(library_calls(self.fake, "PUT"), [])
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertEqual([uris(c) for c in library_calls(self.fake, "PUT")],
                         [[f"spotify:track:{sid(1)}", f"spotify:track:{sid(3)}"]])
        self.assertIn("added 2, already in your Liked Songs 1", self.out)

    def test_removed_from_liked_songs_is_named_and_never_added_again(self):
        self.classification(3)
        self.token()
        (self.data / "added.json").write_text(json.dumps({
            sid(1): {"time": TIME, "music_id": "1", "playlists": ["liked"]},  # added before, then unliked
            sid(2): {"time": TIME, "music_id": "2"},                           # old entry: went into a playlist
            sid(3): {"time": TIME, "music_id": "3", "playlists": ["P"]}}), encoding="utf-8")
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertIn("“Song 1”: added before, no longer in your Liked Songs (did you remove it?)", self.out)
        self.assertEqual(sorted(self.fake.liked), [sid(2), sid(3)])
        self.assertIn("added before and removed from your Liked Songs 1", self.out)
        self.assertEqual(self.added()[sid(3)]["playlists"], ["P", "liked"])

    def test_dry_run_without_login_needs_no_spotify(self):
        self.classification(2)
        (self.data / "added.json").write_text(json.dumps({sid(1): {"time": TIME, "music_id": "1",
                                                                    "playlists": ["liked"]}}), encoding="utf-8")
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertEqual(self.fake.requests, [])
        self.assertIn("can't check what's already in your Liked Songs", self.out)
        self.assertIn("“Song 1”: added before (Liked Songs not checked in the dry run)", self.out)
        self.assertIn(f"Song 2 → {sid(2)}", self.out)

    def test_login_made_for_playlists_says_so_and_writes_nothing(self):
        self.classification(2)
        self.token(scope="playlist-read-private playlist-modify-private")
        for argv in ((), ("--apply",)):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_main(*argv), 1)
                self.assertIn("Your Spotify login only allows playlists, not your Liked Songs.", self.err)
                self.assertIn(f"{i18n.COMMAND} login", self.err)
                self.assertNotIn("Traceback", self.err)
                self.assertEqual(self.fake.requests, [])

    def test_max_and_the_hint_still_work(self):
        self.classification(3)
        self.token()
        self.assertEqual(self.run_main("--max", "1"), 0, self.err)
        self.assertIn("Would add: 1 (--max 1, 2 held back).", self.out)
        self.assertIn("add --apply --max 1", self.out)
        self.assertEqual(self.run_main("--apply", "--max", "1"), 0, self.err)
        self.assertEqual(self.fake.liked, [sid(1)])

    def test_apply_writes_only_the_confirmed_songs(self):
        self.classification(3)
        self.token()
        self.assertEqual(self.run_main("--apply", only={sid(2)}), 0, self.err)
        self.assertEqual(self.fake.liked, [sid(2)])
        self.assertEqual(sorted(self.added()), [sid(2)])

    def test_playlist_option_means_a_playlist_for_this_run(self):
        self.classification(2)
        self.token(scope=None)  # a login without a recorded scope: both targets may try
        self.assertEqual(self.run_main(), 0, self.err)  # without --playlist: Liked Songs
        self.assertIn("Already in your Liked Songs: 0. Would add: 2.", self.out)
        self.fake.requests.clear()
        self.assertEqual(self.run_main("--apply", "--playlist", "Road trip"), 0, self.err)
        self.assertEqual(library_calls(self.fake), [])
        self.assertEqual(self.fake.playlists[0]["name"], "Road trip")
        self.assertEqual(self.fake.items[self.fake.playlists[0]["id"]], [sid(1), sid(2)])

    def test_unknown_value_stops_before_any_request(self):
        self.classification(1)
        self.token()
        self.env_file.write_text("SAVE_TO=likes\n", encoding="utf-8")
        self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("Line 1 of none.env sets SAVE_TO to “likes”, but it has to be liked, playlist or show", self.err)
        self.assertEqual(self.fake.requests, [])

    def test_german(self):
        i18n.set_language("de")
        self.classification(2)
        self.token()
        self.fake.liked = [sid(1)]
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        self.assertIn("Schon in deinen Lieblingssongs: 1. Füge hinzu: 1.", self.out)

    def test_scope_error_names_a_command_that_fixes_it(self):
        # S2: SAVE_TO=liked, logged in for Liked Songs, then `add --apply --playlist X`
        self.classification(2)
        self.token()
        self.assertEqual(self.run_main("--apply", "--playlist", "Road trip"), 1)
        line = next(z for z in self.err.splitlines() if "Log in again with:" in z)
        argv = line.split(i18n.COMMAND + " ", 1)[1].split()
        args = cli.build_parser().parse_args(argv)
        settings = {"api_url": self.fake.url, "accounts_url": self.fake.url, "sleep": self.pauses.append,
                    "redirect_port": 0, "open_browser": self.browser}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.cmd_login(args, settings=settings), 0)
        self.assertEqual(self.fake.calls("GET", "/authorize")[-1]["query"]["scope"], PLAYLIST_SCOPES)
        self.assertEqual(self.run_main("--apply", "--playlist", "Road trip"), 0, self.err)
        self.assertEqual(self.fake.items[self.fake.playlists[0]["id"]], [sid(1), sid(2)])

    def test_a_400_retries_the_songs_of_the_batch_one_by_one(self):
        # S7: one invalid id among 41: the batch of 40 gets 400, then each of its songs is sent alone
        self.classification(41)
        self.token()
        self.fake.invalid = {sid(5)}
        self.assertEqual(self.run_main("--apply"), 0, self.err)
        sizes = [len(uris(c)) for c in library_calls(self.fake, "PUT", "/me/library")]
        self.assertEqual(sizes, [40] + [1] * 40 + [1])
        self.assertEqual(len(self.fake.liked), 40)
        self.assertNotIn(sid(5), self.fake.liked)
        self.assertNotIn(sid(5), self.added())
        self.assertIn(f"“Song 5”: can't be added (Spotify rejects the ID {sid(5)} with 400)", self.out)

    def test_one_song_is_one_song(self):
        # reader C2: no "1 songs"
        self.classification(1)
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertIn("1 song to add (exact matches", self.out)

    def test_unreadable_contains_answer_stops_and_says_what_to_do(self):
        # reader C5: a next step
        self.classification(2)
        self.token()
        self.fake.permanent[("GET", "/me/library/contains")] = (200, {}, {"not": "a list"})
        self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("so nothing was added. Try again in a few minutes.", self.err)
        self.assertEqual(library_calls(self.fake, "PUT"), [])

    def test_unreadable_history_names_both_targets(self):
        # reader C6: the message is about Liked Songs as much as about a playlist
        self.classification(1)
        self.token()
        (self.data / "added.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.run_main("--apply"), 1)
        self.assertIn("songs you removed from your Liked Songs or a playlist earlier can be added again", self.err)
        self.assertEqual(self.fake.requests, [])


class EnvSpellingTest(unittest.TestCase):
    """S1: a SAVE_TO line that is there but not read must never mean liked."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env_file = Path(tmp.name) / "test.env"
        patcher = mock.patch.dict(os.environ, {"TTS_ENV_FILE": str(self.env_file)})
        patcher.start()
        self.addCleanup(patcher.stop)
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)

    def read(self, text):
        self.env_file.write_text(text, encoding="utf-8")
        return sa.read_save_to()

    def test_spaces_around_the_equals_sign(self):
        self.assertEqual(self.read("SAVE_TO = show\n"), "show")

    def test_export_prefix(self):
        self.assertEqual(self.read("export SAVE_TO=show\n"), "show")

    def test_byte_order_mark(self):
        self.assertEqual(self.read("﻿SAVE_TO=show\n"), "show")

    def test_lower_case_key(self):
        self.assertEqual(self.read("save_to=show\n"), "show")

    def test_empty_value_stops_and_names_the_line(self):
        with self.assertRaises(sa.SpotifyError) as caught:
            self.read("# where songs go\nSAVE_TO=\n")
        self.assertIn("Line 2 of test.env sets SAVE_TO to “”, but it has to be liked, playlist or show", str(caught.exception))

    def test_missing_line_still_means_liked(self):
        self.assertEqual(self.read("SPOTIFY_CLIENT_ID=abc\n"), "liked")

    def test_client_id_is_read_the_same_way(self):
        self.env_file.write_text("﻿export spotify_client_id = abc123\n", encoding="utf-8")
        self.assertEqual(sa.client_id_in_file(self.env_file), "abc123")

    def test_the_setup_replaces_such_a_line_instead_of_adding_a_second(self):
        self.env_file.write_text("﻿export save_to = show\nKEEP=1\n", encoding="utf-8")
        setup_wizard.write_env_value(self.env_file, "SAVE_TO", "liked")
        self.assertEqual(self.env_file.read_text(encoding="utf-8"), "SAVE_TO=liked\nKEEP=1\n")


# ---------------------------------------------------------------- add: just show

class ShowTest(RunBase):
    SAVE_TO = "show"

    def write_classification(self):
        rows = [entry("1", "exact", sid(1), "TikTok title 1"), entry("2", "check", sid(2)), entry("3", "check", sid(3)),
                entry("4", "unknown")]
        rows[0]["candidate"].update({"title": "Real Song", "artists": ["Ann", "Bo"]})
        (self.data / "classification.json").write_text(json.dumps(rows), encoding="utf-8")
        (self.data / "decisions.json").write_text(json.dumps({
            "2": decision("add"), "3": decision("skip"), "4": decision("add", spotify_id=sid(44))}), encoding="utf-8")

    def test_lists_the_songs_with_links_without_client_id_login_or_request(self):
        self.write_classification()
        os.environ.pop("SPOTIFY_CLIENT_ID")
        for argv in ((), ("--apply",)):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_main(*argv), 0, self.err)
                self.assertIn(f"  Real Song · Ann, Bo · https://open.spotify.com/track/{sid(1)}", self.out)
                self.assertIn(f"  Title 2 · https://open.spotify.com/track/{sid(2)}", self.out)
                self.assertIn(f"  Title 4 · https://open.spotify.com/track/{sid(44)}", self.out)  # pasted song
                self.assertNotIn(sid(3), self.out)  # skipped
                self.assertIn("then “Save on Spotify” (⊕) in Spotify's player", self.out)
        self.assertEqual(self.run_main("--login"), 0, self.err)
        self.assertIn("needs no Spotify login", self.out)
        self.assertEqual(self.fake.requests, [])
        self.assertFalse((self.data / "added.json").exists())
        self.assertFalse((self.data / "spotify_token.json").exists())

    def test_a_broken_token_file_does_not_matter(self):
        # S6: show needs no login, so it never reads the token file
        self.write_classification()
        (self.data / "spotify_token.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertIn(f"https://open.spotify.com/track/{sid(1)}", self.out)
        self.assertIn("3 songs (exact matches", self.out)

    def test_one_song_is_one_song(self):
        # reader C2
        (self.data / "classification.json").write_text(json.dumps([entry("1", "exact", sid(1))]), encoding="utf-8")
        self.assertEqual(self.run_main(), 0, self.err)
        self.assertIn("1 song (exact matches", self.out)


# ---------------------------------------------------------------- the `add` and `status` commands

class CliTargetTest(CliBase):
    SAVE_TO = "liked"

    def setUp(self):
        super().setUp()
        os.environ["SPOTIFY_CLIENT_ID"] = CLIENT_ID
        self.fake = FakeSpotify(page_max=50)
        self.addCleanup(self.fake.stop)
        self.write("classification.json", [entry("1", "exact", sid(1)), entry("2", "exact", sid(2)),
                                           entry("3", "check", sid(3))])

    def token(self, scope=LIBRARY):
        self.write("spotify_token.json", {"access_token": "ACCESS-TOKEN-SECRET-0", "refresh_token": REFRESH,
                                          "expires_at": 9e12, "scope": scope})

    def settings(self):
        def browser(url):
            def go():
                try:
                    urllib.request.urlopen(url, timeout=10).read()
                except urllib.error.HTTPError:
                    pass
            threading.Thread(target=go, daemon=True).start()
        return {"api_url": self.fake.url, "accounts_url": self.fake.url, "sleep": lambda s: None,
                "redirect_port": 0, "open_browser": browser}

    def add(self, answers, playlist=None, on_question=None):
        it = iter(answers)
        self.prompts = []

        def answer(prompt):
            self.prompts.append(prompt)
            if on_question:
                on_question(prompt)
            return next(it)
        args = SimpleNamespace(apply=False, max=None, playlist=playlist, interactive=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.cmd_add(args, input_fn=answer, settings=self.settings())
        self.out = out.getvalue()
        return code

    def test_yes_saves_exactly_the_listed_songs_to_liked_songs(self):
        self.token()

        def meanwhile(prompt):  # a click on the review page while the question waits
            if "Liked Songs?" in prompt:
                self.write("decisions.json", {"3": {"action": "add", "time": TIME}})
        self.assertEqual(self.add(["y"], on_question=meanwhile), 0, self.out)
        self.assertIn("Add 2 songs to your Liked Songs? [y/N]", self.prompts[-1])
        self.assertEqual(sorted(self.fake.liked), [sid(1), sid(2)])  # not song 3, chosen after the list
        self.assertEqual(self.fake.calls("POST"), [])

    def test_no_writes_nothing(self):
        self.token()
        self.assertEqual(self.add(["n"]), 0, self.out)
        self.assertIn("Add 2 songs to your Liked Songs? [y/N]", self.prompts[-1])
        self.assertEqual(len(library_calls(self.fake, "GET", "/me/library/contains")), 1)
        self.assertEqual(library_calls(self.fake, "PUT"), [])
        self.assertIn("Nothing was added", self.out)

    def test_login_for_playlists_is_named_and_a_new_login_asks_for_liked_songs(self):
        self.token(scope="playlist-read-private playlist-modify-private")
        self.assertEqual(self.add(["n"]), 1, self.out)  # no new login: the dry run stops with one line
        self.assertIn("Your Spotify login only allows playlists. To save to your Liked Songs, log in again.", self.out)
        self.assertEqual(self.fake.requests, [])
        self.assertEqual(self.add(["y", "y"]), 0, self.out)  # log in now, then yes
        self.assertEqual(self.fake.calls("GET", "/authorize")[0]["query"]["scope"], LIBRARY)
        self.assertEqual(sorted(self.fake.liked), [sid(1), sid(2)])

    def test_playlist_option_overrides_the_setting(self):
        self.token()  # logged in for Liked Songs
        self.assertEqual(self.add(["y", "y"], playlist="Road trip"), 0, self.out)  # log in again, then yes
        self.assertIn("Your Spotify login only allows your Liked Songs. To add to a playlist, log in again.", self.out)
        self.assertEqual(self.fake.calls("GET", "/authorize")[0]["query"]["scope"], PLAYLIST_SCOPES)
        self.assertIn("Add these 2 songs to “Road trip” now?", self.prompts[-1])
        self.assertEqual(library_calls(self.fake), [])
        self.assertEqual(self.fake.items[self.fake.playlists[0]["id"]], [sid(1), sid(2)])

    def test_show_needs_no_client_id_and_asks_nothing(self):
        self.env_file.write_text("SAVE_TO=show\n", encoding="utf-8")
        os.environ.pop("SPOTIFY_CLIENT_ID")
        self.assertEqual(self.add([]), 0, self.out)
        self.assertEqual(self.prompts, [])
        self.assertIn(f"https://open.spotify.com/track/{sid(1)}", self.out)
        self.assertNotIn("your own Spotify app", self.out)
        self.assertEqual(self.fake.requests, [])

    def test_status_names_where_songs_go(self):
        self.write("favorites.json", [{"music_id": "1"}])
        self.write("added.json", {sid(1): {"time": "x", "music_id": "1", "playlists": ["liked"]},
                                  sid(2): {"time": "x", "music_id": "2"}})
        for save_to, expected, added in (
                ("liked", "Songs go to: your Liked Songs", "Added to your Liked Songs so far: 1."),
                ("playlist", "Songs go to: the playlist “TikTok favorites”", "Added to “TikTok favorites” so far: 1."),
                ("show", "The tool saves nothing to Spotify. It lists the songs with links", None)):
            with self.subTest(save_to=save_to):
                self.env_file.write_text(f"SAVE_TO={save_to}\n", encoding="utf-8")
                out = []
                self.assertEqual(cli.cmd_status(SimpleNamespace(), out=out.append), 0)
                text = "\n".join(out)
                self.assertIn(expected, text)
                if added:
                    self.assertIn(added, text)
                self.assertEqual("add` for your list with links" in text, save_to == "show")

    def test_target_cannot_change_between_question_and_yes(self):
        # S3: the yes covers the target the question named, even if .env changes meanwhile
        self.write("spotify_token.json", {"access_token": "ACCESS-TOKEN-SECRET-0", "refresh_token": REFRESH,
                                          "expires_at": 9e12})  # no scope field: both targets may try

        def meanwhile(prompt):
            if "Liked Songs?" in prompt:
                self.env_file.write_text("SAVE_TO=playlist\n", encoding="utf-8")
        self.assertEqual(self.add(["y"], on_question=meanwhile), 0, self.out)
        self.assertEqual(sorted(self.fake.liked), [sid(1), sid(2)])
        self.assertEqual(self.fake.playlists, [])

    def test_review_rebuilds_the_page_for_the_current_target(self):
        # S9: after a new choice in the setup, `review` must not show the old target's texts
        (self.data / "review.html").write_text("<p>old page</p>", encoding="utf-8")
        with mock.patch.object(cli.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as launcher, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.cmd_review(SimpleNamespace(port=None, stop=False, no_browser=True)), 0)
        launcher.assert_called_once()
        page_now = (self.data / "review.html").read_text(encoding="utf-8")
        self.assertIn("only saves the songs to your Liked Songs when you click", page_now)
        self.env_file.write_text("SAVE_TO=show\n", encoding="utf-8")
        with mock.patch.object(cli.subprocess, "run", return_value=SimpleNamespace(returncode=0)), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.cmd_review(SimpleNamespace(port=None, stop=False, no_browser=True)), 0)
        self.assertIn("Save on Spotify", (self.data / "review.html").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- setup

class SetupTargetTest(unittest.TestCase):
    # the fixture of test_setup_wizard.WizardTest without its tests (a subclass would run them all again)
    setUp = test_setup_wizard.WizardTest.setUp
    browser = test_setup_wizard.WizardTest.browser
    run_wizard = test_setup_wizard.WizardTest.run_wizard

    def test_3_just_show_skips_every_app_step(self):
        os.environ.pop("SPOTIFY_CLIENT_ID", None)
        self.assertEqual(self.run_wizard(["3"]), 0, self.out)
        self.assertIn("Where should matched songs go?", self.out)
        self.assertEqual(sa.env_value(self.env_file, "SAVE_TO"), "show")
        self.assertIsNone(setup_wizard.saved_client_id(self.env_file))
        self.assertNotIn("Step 1 of 5", self.out)
        self.assertIn(f"{i18n.COMMAND} <your-export.zip>", self.out)
        self.assertEqual(self.opened, [])
        self.assertEqual(self.fake.requests, [])

    def test_enter_means_liked_songs_with_the_library_scopes(self):
        self.assertEqual(self.run_wizard(["", "y", "", "", HEX]), 0, self.out)
        self.assertEqual(sa.env_value(self.env_file, "SAVE_TO"), "liked")
        self.assertEqual(self.fake.calls("GET", "/authorize")[0]["query"]["scope"], LIBRARY)
        self.assertEqual(len(self.fake.calls("GET", "/me")), 1)
        self.assertEqual(self.fake.calls("GET", "/me/playlists"), [])
        self.assertIn("Step 5 of 5", self.out)
        self.assertIn("It works: Spotify answers and accepts your login.", self.out)

    def test_2_asks_the_playlist_name(self):
        self.assertEqual(self.run_wizard(["2", "Road trip", "y", "", "", HEX]), 0, self.out)
        self.assertIn("Name of the playlist (Enter = TikTok favorites): ", self.prompts)
        # S4: typing the name of an existing playlist of your own adds to it, and the setup says so
        self.assertIn("If one of your playlists already has this name, the songs go into it.", self.out)
        self.assertIn("or the name of one of your playlists to add to that one", self.out)
        self.assertEqual(sa.env_value(self.env_file, "SAVE_TO"), "playlist")
        self.assertEqual(json.loads((self.data / "playlist.json").read_text(encoding="utf-8")), {"name": "Road trip"})
        self.assertEqual(self.fake.calls("GET", "/authorize")[0]["query"]["scope"], PLAYLIST_SCOPES)

    def test_other_answers_ask_again_and_an_abort_changes_nothing(self):
        self.assertEqual(self.run_wizard(["x", "1", "n"]), 1, self.out)
        self.assertIn("Please type 1, 2 or 3.", self.out)
        self.assertFalse(self.env_file.exists())
        # reader A5: without Premium there is still option 3
        self.assertIn(f"Run `{i18n.COMMAND} setup` again and choose 3 (just show me).", self.out)

    def test_every_option_asks_before_writing_and_apply_skips_it(self):
        # reader A2: not only option 1 asks
        self.assertEqual(self.run_wizard(["3"]), 0, self.out)
        self.assertIn("With 1 and 2 the tool shows you the list and asks before it saves anything", self.out)
        self.assertIn("add --apply", self.out)
        self.assertIn("  3  Just show me.", self.out)

    def test_german(self):
        i18n.set_language("de")
        self.assertEqual(self.run_wizard(["3"]), 0, self.out)
        self.assertIn("Wohin sollen die passenden Songs?", self.out)
        self.assertIn("<dein-export.zip>", self.out)


# ---------------------------------------------------------------- the review page

S = {c: c * 22 for c in "ABC"}


def _classification():
    def tt(original=False):
        return {"title": "Song", "authorName": "B", "original": original, "duration": 20, "audio_file": None,
                "cover_file": None}

    def cand(s):
        return {"spotify_id": s, "title": "Song", "artists": ["B"], "album": None, "year": None, "has_data": True}
    return [{"music_id": "1", "category": "exact", "reason": {"code": "exact_match", "params": {}}, "tiktok": tt(),
             "candidate": cand(S["A"])},
            {"music_id": "2", "category": "check", "reason": {"code": "upload_mapped", "params": {}},
             "tiktok": tt(True), "candidate": cand(S["B"])},
            {"music_id": "3", "category": "check", "reason": {"code": "upload_mapped", "params": {}},
             "tiktok": tt(True), "candidate": cand(S["C"])}]


def _embedded(h):
    return json.loads(h.split('<script type="application/json" id="i18n">', 1)[1].split("</script>", 1)[0])


class PageTargetTest(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)

    def test_liked_texts_in_english_and_german(self):
        for lang, group, footer in (
                ("en", "Spotify song already in your Liked Songs", "only saves the songs to your Liked Songs when you click"),
                ("de", "Spotify-Song schon in deinen Lieblingssongs", "speichert die Songs erst in deinen Lieblingssongs")):
            with self.subTest(lang=lang):
                h = page.build_page(_classification(), added={S["A"], S["B"]}, lang=lang, target="liked")
                self.assertIn(group, h)
                self.assertIn(footer, h)
                texts = _embedded(h)[lang]
                self.assertEqual(texts["page.group_in_playlist_title"], group)  # what the client renders
                self.assertNotIn("Spotify song already in the playlist", json.dumps(_embedded(h)["en"]))
        h = page.build_page(_classification(), added={S["A"]}, target="liked")
        self.assertIn(">In your Liked Songs<", h)  # the tag in the exact list
        self.assertEqual(_embedded(h)["en"]["page.status_will_add"], "Will be added")  # the pill stays

    def test_show_texts_in_english_and_german(self):
        for lang, pill, button, footer, go in (
                ("en", "On your list", "Add to list", "then “Save on Spotify” (⊕) in Spotify's player", "See your list"),
                ("de", "Auf deiner Liste", "Auf die Liste", "dann auf „Save on Spotify“ (⊕) im Spotify-Player", "Liste ansehen")):
            with self.subTest(lang=lang):
                h = page.build_page(_classification(), lang=lang, target="show")
                texts = _embedded(h)[lang]
                self.assertEqual(texts["page.status_will_add"], pill)
                self.assertEqual(texts["page.btn_add"], button)  # our button is not Spotify's save
                self.assertIn(f">{button}</span>", h)
                self.assertIn(footer, h)
                self.assertIn("Save on Spotify", texts["page.done_intro"])
                # the way on is the start page's list with links, not "Add your songs"
                self.assertEqual(texts["web.review_add"], go)
                self.assertIn(f'href="/#add"><span data-i18n="web.review_add">{go}</span>', h)
        h = page.build_page(_classification(), target="show")
        self.assertIn(">Automatically on your list</small>", h)
        self.assertIn("opens the song on Spotify, where you save it", h)

    def test_playlist_keeps_its_texts(self):
        h = page.build_page(_classification(), added={S["B"]}, target="playlist")
        self.assertIn("Spotify song already in the playlist", h)
        self.assertIn(">Will be added automatically</small>", h)

    def test_main_counts_what_went_to_the_current_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / "test.env"
            with mock.patch.dict(os.environ, {"TTS_DATA_DIR": tmp, "TTS_LANG": "en", "TTS_ENV_FILE": str(env_file)}):
                Path(tmp, "classification.json").write_text(json.dumps(_classification()), encoding="utf-8")
                Path(tmp, "added.json").write_text(json.dumps({
                    S["B"]: {"time": "x", "music_id": "2", "playlists": ["liked"]},
                    S["C"]: {"time": "x", "music_id": "3", "playlists": ["P"]}}), encoding="utf-8")
                Path(tmp, "playlist.json").write_text(json.dumps({"id": "P", "name": "Mine"}), encoding="utf-8")
                for save_to, done in (("liked", "2"), ("playlist", "3")):
                    with self.subTest(save_to=save_to):
                        env_file.write_text(f"SAVE_TO={save_to}\n", encoding="utf-8")
                        with contextlib.redirect_stdout(io.StringIO()):
                            self.assertEqual(page.main([]), 0)
                        h = Path(tmp, "review.html").read_text(encoding="utf-8")
                        in_target = re.findall(r'data-id="(\d)" data-candidate="[A-Z]+" data-group="in_playlist"', h)
                        self.assertEqual(in_target, [done])


if __name__ == "__main__":
    unittest.main()
