"""The one command: status, language, the order of the run steps, and the add flow that asks before writing."""
import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tiktok_to_spotify import cli, i18n
from fake_spotify import CLIENT_ID, REFRESH, FakeSpotify


def sid(n):
    return f"{n:022d}"


def entry(mid, category, candidate=None, title=None):
    return {"music_id": mid, "category": category, "tiktok": {"title": title or f"Song {mid}"},
            "candidate": {"spotify_id": candidate} if candidate else None}


class Base(unittest.TestCase):
    SAVE_TO = "playlist"  # the tests from before the setting existed test the playlist

    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        self.env_file = Path(self.tmp.name) / "none.env"  # no Client ID in it
        self.env_file.write_text(f"SAVE_TO={self.SAVE_TO}\n", encoding="utf-8")
        env = {"TTS_DATA_DIR": str(self.data), "TTS_ENV_FILE": str(self.env_file), "TTS_LANG": "en"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("SPOTIFY_CLIENT_ID", None)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        self.out, self.err = out.getvalue(), err.getvalue()
        return code

    def write(self, name, value):
        (self.data / name).write_text(json.dumps(value), encoding="utf-8")


class StatusTest(Base):
    def test_no_data_explains_the_export(self):
        self.assertEqual(self.run_cli(), 0)
        self.assertIn("Start with your TikTok data export", self.out)
        self.assertIn("Download your data", self.out)

    def test_counts_and_next_step(self):
        self.write("favorites.json", [{"music_id": str(i)} for i in range(5)])
        self.write("classification.json", [entry("1", "exact", sid(1)), entry("2", "check", sid(2)),
                                           entry("3", "check", sid(3)), entry("4", "unknown"),
                                           entry("5", "unavailable")])
        self.write("decisions.json", {"2": {"action": "add", "time": "x"}, "4": {"action": "reset", "time": "x"}})
        self.write("added.json", {sid(1): {"time": "x", "music_id": "1"}})
        self.assertEqual(self.run_cli("status"), 0)
        self.assertIn("5 saved sounds read", self.out)
        self.assertIn("Exact matches: 1 · your call: 2 · no song info: 1 · unavailable: 1", self.out)
        self.assertIn("Decided on the review page: 1 of 3.", self.out)
        self.assertIn("Added to “TikTok favorites” so far: 1.", self.out)
        self.assertIn(f"{i18n.COMMAND} setup", self.out)  # no client id yet

    def test_german(self):
        self.assertEqual(self.run_cli("--lang", "de", "status"), 0)
        self.assertIn("Fang mit deinem TikTok-Datenexport an", self.out)
        self.assertEqual(self.run_cli("status", "--lang=de"), 0)
        self.assertIn("Deine Daten herunterladen", self.out)

    def test_bad_language_and_unknown_command(self):
        self.assertEqual(self.run_cli("--lang", "fr", "status"), 2)
        self.assertEqual(self.run_cli("status", "--nope"), 2)
        self.assertIn("--help", self.err)


class RunTest(Base):
    def test_missing_export_is_run_implicitly_and_explained(self):
        self.assertEqual(self.run_cli(str(Path(self.tmp.name) / "missing.zip")), 1)
        self.assertIn("Not found", self.err)
        self.assertIn("Download your data", self.err)

    def fake_steps(self, fail_at=None, code=1):
        calls = []

        def run(command, cwd=None, env=None, **kw):
            calls.append((command, env))
            name = " ".join(map(str, command))
            if fail_at and fail_at in name:
                return SimpleNamespace(returncode=code)
            if "tiktok_to_spotify.classify" in name:
                self.write("classification.json", [entry("1", "exact", sid(1)), entry("2", "check", sid(2))])
            return SimpleNamespace(returncode=0)
        return calls, run

    def test_steps_in_order_with_language(self):
        export = Path(self.tmp.name) / "export.zip"
        export.write_bytes(b"x")
        calls, run = self.fake_steps()
        with mock.patch.object(cli, "check_prerequisites", return_value=True), \
                mock.patch.object(cli.subprocess, "run", side_effect=run):
            self.assertEqual(self.run_cli("--lang", "de", str(export), "--no-browser", "--port", "9123"), 0)
        names = [" ".join(map(str, c[0][1:])) for c in calls]
        self.assertEqual([n.split()[1] if n.startswith("-m") else Path(n.split()[0]).name for n in names],
                         ["tiktok_to_spotify.export_reader", "tiktok_metadata.mjs", "tiktok_to_spotify.spotify_pages",
                          "tiktok_to_spotify.classify", "tiktok_to_spotify.review_page", "tiktok_to_spotify.launcher"])
        self.assertTrue(names[0].endswith(str(export.resolve())))
        self.assertIn("--no-browser", names[-1])
        self.assertIn("9123", names[-1])
        self.assertTrue(all(env["TTS_LANG"] == "de" for _, env in calls))

    def test_captcha_stop_passes_exit_2_and_says_how_to_resume(self):
        export = Path(self.tmp.name) / "export.zip"
        export.write_bytes(b"x")
        calls, run = self.fake_steps(fail_at="tiktok_metadata.mjs", code=2)
        with mock.patch.object(cli, "check_prerequisites", return_value=True), \
                mock.patch.object(cli.subprocess, "run", side_effect=run):
            self.assertEqual(self.run_cli("run", str(export), "--accept-missing"), 2)
        self.assertEqual(len(calls), 2)  # nothing after the stopped step
        self.assertIn("--accept-missing", calls[1][0])
        self.assertIn("continues where it stopped", self.err)

    def test_missing_prerequisites_stop_before_any_step(self):
        export = Path(self.tmp.name) / "export.zip"
        export.write_bytes(b"x")
        with mock.patch.object(cli, "check_prerequisites", return_value=False), \
                mock.patch.object(cli.subprocess, "run") as run:
            self.assertEqual(self.run_cli("run", str(export)), 1)
        run.assert_not_called()

    def test_review_without_page(self):
        self.assertEqual(self.run_cli("review"), 1)
        self.assertIn("no review page yet", self.err)


class AskTest(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)

    def test_answers(self):
        for answers, default, expected in ((["y"], False, True), (["ja"], False, True), (["J"], False, True),
                                           (["n"], True, False), ([""], True, True), ([""], False, False),
                                           (["maybe", "yes"], False, True)):
            with self.subTest(answers=answers, default=default):
                it = iter(answers)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertIs(cli.ask("?", default=default, input_fn=lambda _: next(it)), expected)

    def test_end_of_input_takes_the_default(self):
        def eof(_):
            raise EOFError
        self.assertIs(cli.ask("?", default=True, input_fn=eof), True)


class AddPassesTheConfirmedSongsTest(Base):
    def test_yes_applies_exactly_the_listed_songs(self):
        from tiktok_to_spotify import spotify_add
        calls = []

        def fake_main(argv, hint=True, summary=None, only=None, **settings):
            calls.append((list(argv), only))
            if summary is not None:
                summary.update({"new": 1, "playlist": "Road trip", "logged_in": True, "ids": ["A" * 22]})
            return 0
        args = SimpleNamespace(apply=False, max=None, playlist=None, interactive=True)
        with mock.patch.object(spotify_add, "main", side_effect=fake_main), \
                mock.patch.object(spotify_add, "read_client_id", return_value="x"), \
                mock.patch.object(spotify_add.Spotify, "logged_in", return_value=True), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.cmd_add(args, input_fn=lambda _: "y", settings={}), 0)
        self.assertEqual(calls[-1], (["--apply"], {"A" * 22}))

    def test_status_survives_a_broken_added_file(self):
        self.write("favorites.json", [{"music_id": "1", "link": "x", "date": "d"}])
        self.write("classification.json", [entry("1", "exact", sid(1))])
        self.write("added.json", [1, 2])
        out = []
        self.assertEqual(cli.cmd_status(SimpleNamespace(), out=out.append), 0)


class AddTest(Base):
    def setUp(self):
        super().setUp()
        os.environ["SPOTIFY_CLIENT_ID"] = CLIENT_ID
        self.fake = FakeSpotify(page_max=50)
        self.addCleanup(self.fake.stop)
        self.write("classification.json", [entry("1", "exact", sid(1)), entry("2", "exact", sid(2))])

    def token(self):
        self.write("spotify_token.json", {"access_token": "ACCESS-TOKEN-SECRET-0", "refresh_token": REFRESH,
                                          "expires_at": 9e12})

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

    def add(self, answers, interactive=True, apply=False):
        it = iter(answers)
        args = SimpleNamespace(apply=apply, max=None, playlist=None, interactive=interactive)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.cmd_add(args, input_fn=lambda _: next(it), settings=self.settings())
        self.out = out.getvalue()
        return code

    def playlist_items(self):
        return self.fake.items[self.fake.playlists[0]["id"]] if self.fake.playlists else []

    def test_dry_run_then_yes_adds(self):
        self.token()
        self.assertEqual(self.add(["y"]), 0, self.out)
        self.assertIn("DRY RUN", self.out)
        self.assertEqual(self.playlist_items(), [sid(1), sid(2)])
        self.assertIn("added 2", self.out)

    def test_dry_run_then_no_writes_nothing(self):
        self.token()
        self.assertEqual(self.add(["n"]), 0, self.out)
        self.assertEqual([c for c in self.fake.calls() if c["method"] == "POST"], [])
        self.assertIn("Nothing was added", self.out)
        self.assertNotIn("--apply", self.out)  # the question replaces the hint

    def test_not_logged_in_logs_in_first(self):
        self.assertEqual(self.add(["y", "y"]), 0, self.out)
        self.assertIn("Logged in.", self.out)
        self.assertEqual(self.playlist_items(), [sid(1), sid(2)])

    def test_not_interactive_is_a_dry_run_with_the_hint(self):
        self.token()
        self.assertEqual(self.add([], interactive=False), 0, self.out)
        self.assertIn("add --apply", self.out)
        self.assertEqual(self.fake.playlists, [])

    def test_apply_does_not_ask(self):
        self.token()
        self.assertEqual(self.add([], interactive=True, apply=True), 0, self.out)
        self.assertEqual(self.playlist_items(), [sid(1), sid(2)])

    def test_without_client_id_offers_setup(self):
        os.environ.pop("SPOTIFY_CLIENT_ID")
        self.assertEqual(self.add([], interactive=False), 1)
        self.assertIn("SPOTIFY_CLIENT_ID is missing", self.out)
        self.assertEqual(self.add(["n"], interactive=True), 1)
        self.assertIn("your own Spotify app", self.out)
        self.assertEqual(self.fake.calls(), [])


if __name__ == "__main__":
    unittest.main()
