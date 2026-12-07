"""The one command: status, language, the order of the run steps, and the add flow that asks before writing."""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tiktok_to_spotify import cli, i18n, paths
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
        self.assertEqual(self.run_cli("status"), 0)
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


class PortTest(Base):
    """The start page's port can be moved: another program may hold 8765 (AnkiConnect does by default)."""

    def test_the_main_command_takes_a_port(self):
        with mock.patch("tiktok_to_spotify.launcher.main", return_value=0) as start:
            self.assertEqual(cli.main(["--port", "19187"]), 0)
            self.assertEqual(cli.main([]), 0)
        self.assertEqual(start.call_args_list, [mock.call(["launcher", "--port", "19187"]), mock.call(["launcher"])])

    def test_a_port_before_the_command_counts_for_it(self):
        seen = []
        with mock.patch.object(cli, "cmd_review", side_effect=lambda args: seen.append(args.port) or 0):
            self.assertEqual(cli.main(["--port", "19187", "review", "--stop"]), 0)
            self.assertEqual(cli.main(["review", "--stop", "--port", "19186"]), 0)
            self.assertEqual(cli.main(["review", "--stop"]), 0)
        self.assertEqual(seen, [19187, 19186, None])

    def test_a_port_before_the_export_still_reads_the_export(self):
        seen = []
        with mock.patch.object(cli, "cmd_run", side_effect=lambda args: seen.append((args.export, args.port)) or 0):
            self.assertEqual(cli.main(["--port", "19187", "my-export.zip"]), 0)
            self.assertEqual(cli.main(["--port=19186", "my-export.zip"]), 0)
            self.assertEqual(cli.main(["my-export.zip", "--port", "19185"]), 0)
        self.assertEqual(seen, [("my-export.zip", 19187), ("my-export.zip", 19186), ("my-export.zip", 19185)])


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
                         ["tiktok_to_spotify.export_reader", "tiktok_to_spotify.tiktok_metadata", "tiktok_to_spotify.spotify_pages",
                          "tiktok_to_spotify.classify", "tiktok_to_spotify.review_page", "tiktok_to_spotify.launcher"])
        self.assertTrue(names[0].endswith(str(export.resolve())))
        self.assertIn("--no-browser", names[-1])
        self.assertIn("9123", names[-1])
        self.assertTrue(all(env["TTS_LANG"] == "de" for _, env in calls))

    def test_captcha_stop_passes_exit_2_and_says_how_to_resume(self):
        export = Path(self.tmp.name) / "export.zip"
        export.write_bytes(b"x")
        calls, run = self.fake_steps(fail_at="tiktok_to_spotify.tiktok_metadata", code=2)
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


class CheckTest(Base):
    """`check`: Python, Playwright for Python, a browser that starts. No Node.js any more."""

    def lines(self, **kw):
        out = []
        ok = cli.check_prerequisites(out=out.append, **kw)
        return ok, out

    def test_no_node_anywhere(self):
        with mock.patch.object(cli.subprocess, "run", side_effect=AssertionError("no process may be started")):
            ok, out = self.lines()
        self.assertTrue(ok)
        self.assertEqual(len(out), 2)
        self.assertRegex(out[0], r"^Python 3\.\d+\.\d+: ok$")
        self.assertEqual(out[1], "Playwright: ok")
        self.assertFalse(hasattr(cli, "NODE_SCRIPT") or hasattr(cli, "node_version"))
        self.assertNotIn("Node", " ".join(out))

    def test_old_python_is_named_with_the_version_needed(self):
        with mock.patch.object(cli, "MIN_PYTHON", (99, 0)):
            ok, out = self.lines()
        self.assertFalse(ok)
        self.assertIn("This needs Python 3.10 or newer.", out)

    def test_playwright_missing_says_how_to_install_it(self):
        with mock.patch.object(cli.importlib.util, "find_spec", return_value=None):
            ok, out = self.lines(with_browser=True)
        self.assertFalse(ok)
        self.assertEqual(out[-1], "Playwright for Python isn't installed. Run `pip install playwright`.")
        self.assertEqual(len(out), 2, "stops before the browser")

    def test_browser_ok_shows_its_version(self):
        with mock.patch.object(cli, "browser_version", return_value="131.0"):
            ok, out = self.lines(with_browser=True)
        self.assertTrue(ok)
        self.assertEqual(out[-1], "Browser: ok (131.0)")

    def test_no_browser_says_the_one_command(self):
        from tiktok_to_spotify import tiktok_metadata

        missing = tiktok_metadata.BrowserMissing(i18n.t("browser.missing", install=tiktok_metadata.install_command()))
        with mock.patch.object(cli, "browser_version", side_effect=missing):
            ok, out = self.lines(with_browser=True)
        self.assertFalse(ok)
        self.assertIn("-m playwright install chromium", out[-1])

    def test_a_real_browser_starts_here(self):
        ok, out = self.lines(with_browser=True)
        self.assertTrue(ok, out)
        self.assertRegex(out[-1], r"^Browser: ok \(\d+\.")

    def test_check_command_prints_spotify_line_and_the_verdict(self):
        from tiktok_to_spotify import tiktok_metadata

        with mock.patch.object(cli, "browser_version", return_value="1.0"):
            self.assertEqual(self.run_cli("check"), 0)
        self.assertIn("Browser: ok (1.0)", self.out)
        self.assertIn("Spotify app: not set up yet", self.out)
        self.assertIn("Everything you need is there.", self.out)
        with mock.patch.object(cli, "browser_version", side_effect=tiktok_metadata.BrowserMissing("No browser")):
            self.assertEqual(self.run_cli("check"), 1)
        self.assertIn("Something is missing, see above.", self.out)

    def test_german_check_texts(self):
        i18n.set_language("de")
        with mock.patch.object(cli.importlib.util, "find_spec", return_value=None):
            ok, out = self.lines()
        self.assertEqual(out[-1], "Playwright für Python ist nicht installiert. Führe `pip install playwright` aus.")


class StepsRunWhereThePackageIsTest(Base):
    """Every step and the review server start in the package's parent folder, never in the user's current folder:
    `python -m` puts the current folder first on sys.path, so a `tiktok_to_spotify/` or `json.py` there would run
    instead of the installed code."""

    def test_steps_and_review_run_in_the_package_parent_in_every_case(self):
        export = Path(self.tmp.name) / "export.zip"
        export.write_bytes(b"x")
        (self.data / "review.html").write_text("<html></html>", encoding="utf-8")
        seen = []

        def run(command, cwd=None, env=None, **kw):
            seen.append((cwd, env))
            return SimpleNamespace(returncode=0)

        for checkout in (paths.ROOT, None):
            seen.clear()
            with mock.patch.object(cli, "check_prerequisites", return_value=True), \
                    mock.patch.object(cli, "checkout_dir", return_value=checkout), \
                    mock.patch.object(cli.subprocess, "run", side_effect=run):
                self.assertEqual(self.run_cli("run", str(export), "--no-browser"), 0)
                self.assertEqual(self.run_cli("review", "--stop"), 0)
            self.assertEqual(len(seen), 7)
            for cwd, env in seen:
                self.assertEqual(cwd, paths.ROOT)
                if checkout:
                    self.assertTrue(env["PYTHONPATH"].startswith(str(checkout)))
                else:
                    self.assertNotIn(str(paths.ROOT), env.get("PYTHONPATH", ""),
                                     "an installed package needs no PYTHONPATH")

    def test_a_planted_package_in_the_current_folder_is_not_used(self):
        here = Path(self.tmp.name) / "downloads"
        (here / "tiktok_to_spotify").mkdir(parents=True)
        marker = here / "PLANTED-RAN"
        (here / "tiktok_to_spotify" / "__init__.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n",
                                                                encoding="utf-8")
        (here / "json.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n", encoding="utf-8")
        old = os.getcwd()
        os.chdir(here)
        self.addCleanup(os.chdir, old)
        out = io.StringIO()
        for checkout in (paths.ROOT, None):
            with contextlib.redirect_stdout(out), mock.patch.object(cli, "checkout_dir", return_value=checkout):
                code = cli._step(1, 1, "planted", [sys.executable, "-m", "tiktok_to_spotify.i18n"], cli._env())
            self.assertEqual(code, 0)
            self.assertFalse(marker.exists(), "the package or json.py of the current folder ran")


class PlacesTest(Base):
    """`status` and `check` name the settings file and the data folder in use, and the other candidate that exists
    but is ignored. Contents are never read or printed."""

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        self.root, self.user = base / "checkout", base / "user"
        for folder in (self.root, self.user, self.root / "data", self.user / "data"):
            folder.mkdir(parents=True, exist_ok=True)
        (self.root / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
        (self.root / ".env").write_text("SPOTIFY_CLIENT_ID=CHECKOUT-MARKER\n", encoding="utf-8")
        (self.user / "settings.env").write_text("SAVE_TO=show\n# USER-MARKER\n", encoding="utf-8")
        for patcher in (mock.patch.object(paths, "ROOT", self.root),
                        mock.patch.dict(os.environ, {"TTS_STATE_DIR": str(self.user)})):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("TTS_ENV_FILE", None)
        os.environ.pop("TTS_DATA_DIR", None)

    def never_open_the_ignored_file(self):
        guarded = (self.root / ".env").resolve()
        real_open, real_read_text = open, Path.read_text

        def hit(p):
            try:
                return Path(p).resolve() == guarded
            except (TypeError, ValueError, OSError):
                return False

        def fail(*a, **k):
            raise AssertionError("the ignored file was opened")

        return (mock.patch("builtins.open", lambda f, *a, **k: fail() if hit(f) else real_open(f, *a, **k)),
                mock.patch.object(Path, "read_text", lambda s, *a, **k: fail() if hit(s) else real_read_text(s, *a, **k)))

    def test_status_names_both_places_and_the_ignored_ones(self):
        guards = self.never_open_the_ignored_file()
        with guards[0], guards[1]:
            self.assertEqual(self.run_cli("status"), 0)
        self.assertIn(f"Settings file: {self.user / 'settings.env'}", self.out)
        self.assertIn(f"Also found, not used: {self.root / '.env'}", self.out)
        self.assertIn(f"Data folder: {self.user / 'data'}", self.out)
        self.assertIn(f"Also found, not used: {self.root / 'data'}", self.out)
        self.assertNotIn("MARKER", self.out)

    def test_check_names_both_places_and_the_ignored_ones(self):
        guards = self.never_open_the_ignored_file()
        with guards[0], guards[1], mock.patch.object(cli, "browser_version", return_value="1.0"):
            self.assertEqual(self.run_cli("check"), 0)
        self.assertIn(f"Settings file: {self.user / 'settings.env'}", self.out)
        self.assertIn(f"Also found, not used: {self.root / '.env'}", self.out)
        self.assertIn(f"Data folder: {self.user / 'data'}", self.out)
        self.assertIn(f"Also found, not used: {self.root / 'data'}", self.out)
        self.assertNotIn("MARKER", self.out)

    def test_nothing_is_called_ignored_when_there_is_only_one_candidate(self):
        (self.root / ".env").unlink()
        (self.root / "data").rmdir()
        self.assertEqual(self.run_cli("status"), 0)
        self.assertIn(f"Settings file: {self.user / 'settings.env'}", self.out)
        self.assertNotIn("not used", self.out)

    def test_an_explicit_settings_file_makes_both_defaults_ignored(self):
        mine = Path(self.tmp.name) / "mine.txt"
        with mock.patch.dict(os.environ, {"TTS_ENV_FILE": str(mine)}):
            self.assertEqual(self.run_cli("status"), 0)
        self.assertIn(f"Settings file: {mine}", self.out)
        self.assertIn(f"Also found, not used: {self.user / 'settings.env'}", self.out)
        self.assertIn(f"Also found, not used: {self.root / '.env'}", self.out)

    def test_german_texts(self):
        self.assertEqual(self.run_cli("--lang", "de", "status"), 0)
        self.assertIn(f"Einstellungsdatei: {self.user / 'settings.env'}", self.out)
        self.assertIn(f"Auch gefunden, wird nicht benutzt: {self.root / '.env'}", self.out)
        self.assertIn(f"Datenordner: {self.user / 'data'}", self.out)


if __name__ == "__main__":
    unittest.main()
