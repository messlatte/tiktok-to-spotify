"""Guided setup of the user's own Spotify app: every step against a local fake of Spotify, nothing real."""
import contextlib
import io
import os
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import fake_spotify
from fake_spotify import FakeSpotify
from tiktok_to_spotify import i18n, paths, setup_wizard

HEX = "0123456789abcdef0123456789abcdef"
OTHER = "fedcba9876543210fedcba9876543210"
PL = ["2", ""]  # where songs go: 2 = a new playlist, Enter = the default name (the tests from before)


class ClientIdTest(unittest.TestCase):
    def test_valid(self):
        for text, ok in ((HEX, True), (HEX.upper(), True), ("  " + HEX + "\n", True), (HEX[:-1], False),
                         (HEX + "0", False), ("g" * 32, False), ("", False), (None, False),
                         ("SPOTIFY_CLIENT_ID=" + HEX, False)):
            with self.subTest(text=text):
                self.assertIs(setup_wizard.valid_client_id(text), ok)

    def test_redirect_uri_is_exactly_what_the_app_must_register(self):
        self.assertEqual(setup_wizard.redirect_uri(), "http://127.0.0.1:8766/callback")


class EnvFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = Path(self.tmp.name) / ".env"

    def test_keeps_other_lines_and_replaces_the_id(self):
        self.env.write_text("# mine\nOTHER=1\nSPOTIFY_CLIENT_ID=" + OTHER + "\nLAST=2\n", encoding="utf-8")
        setup_wizard.write_client_id(self.env, HEX)
        self.assertEqual(self.env.read_text(encoding="utf-8"),
                         "# mine\nOTHER=1\nSPOTIFY_CLIENT_ID=" + HEX + "\nLAST=2\n")
        self.assertEqual(setup_wizard.saved_client_id(self.env), HEX)
        self.assertEqual([p.name for p in Path(self.tmp.name).iterdir()], [".env"])  # no temp file left

    def test_appends_when_missing(self):
        self.env.write_text("OTHER=1", encoding="utf-8")
        setup_wizard.write_client_id(self.env, HEX)
        self.assertEqual(self.env.read_text(encoding="utf-8"), "OTHER=1\nSPOTIFY_CLIENT_ID=" + HEX + "\n")

    def test_starts_from_the_example(self):
        setup_wizard.write_client_id(self.env, HEX)
        text = self.env.read_text(encoding="utf-8")
        example = (paths.ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertEqual(text.count("SPOTIFY_CLIENT_ID="), 1)
        self.assertIn("SPOTIFY_CLIENT_ID=" + HEX, text)
        self.assertTrue(text.startswith(example.split("SPOTIFY_CLIENT_ID=")[0]))  # the comment is kept

    def test_saved_client_id(self):
        self.assertIsNone(setup_wizard.saved_client_id(self.env))
        self.env.write_text('SPOTIFY_CLIENT_ID="' + HEX + '"\n', encoding="utf-8")
        self.assertEqual(setup_wizard.saved_client_id(self.env), HEX)
        self.env.write_text("SPOTIFY_CLIENT_ID=\n", encoding="utf-8")
        self.assertIsNone(setup_wizard.saved_client_id(self.env))


class WizardTest(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        self.env_file = Path(self.tmp.name) / ".env"
        patcher = mock.patch.dict(os.environ, {"TTS_DATA_DIR": str(self.data), "TTS_ENV_FILE": str(self.env_file),
                                               "TTS_STATE_DIR": str(Path(self.tmp.name) / "state")})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("SPOTIFY_CLIENT_ID", None)
        self.fake = FakeSpotify()
        self.addCleanup(self.fake.stop)
        id_patch = mock.patch.object(fake_spotify, "CLIENT_ID", HEX)  # the fake accepts only this id
        id_patch.start()
        self.addCleanup(id_patch.stop)
        self.opened = []

    def browser(self, url):
        self.opened.append(url)
        if url == setup_wizard.DASHBOARD:
            return True

        def go():
            try:
                urllib.request.urlopen(url, timeout=10).read()
            except urllib.error.HTTPError:
                pass
        threading.Thread(target=go, daemon=True).start()
        return True

    def run_wizard(self, answers, port=0):
        it = iter(answers)
        self.prompts = []

        def answer(prompt):
            self.prompts.append(prompt)
            return next(it)
        lines = []
        settings = {"api_url": self.fake.url, "accounts_url": self.fake.url, "sleep": lambda s: None,
                    "redirect_port": port, "open_browser": self.browser}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = setup_wizard.run(input_fn=answer, output=lines.append, settings=settings)
        self.out = "\n".join(lines) + out.getvalue()
        for secret in ("ACCESS-TOKEN-SECRET", "REFRESH-SECRET", "CODE-SECRET", HEX):
            self.assertNotIn(secret, self.out)  # neither tokens nor the Client ID are ever printed
        return code

    def test_full_run(self):
        code = self.run_wizard([*PL, "y", "", "", "not-an-id", HEX])
        self.assertEqual(code, 0, self.out)
        self.assertEqual(setup_wizard.saved_client_id(self.env_file), HEX)
        self.assertEqual(self.opened[0], setup_wizard.DASHBOARD)
        self.assertIn("/authorize", self.opened[1])
        self.assertIn("That doesn't look like a Client ID", self.out)
        self.assertIn("http://127.0.0.1:8766/callback", self.out)  # the Redirect URI to register
        for n in range(1, 6):
            self.assertIn(f"Step {n} of 5", self.out)
        self.assertIn("It works", self.out)
        self.assertIn(f"{i18n.COMMAND} add", self.out)
        self.assertEqual(len(self.fake.calls("GET", "/me/playlists")), 1)
        self.assertTrue((self.data / "spotify_token.json").is_file())

    def test_no_premium_stops_before_anything(self):
        self.assertEqual(self.run_wizard([*PL, "n"]), 1)
        self.assertIn("review page works without Spotify", self.out)
        self.assertEqual(self.opened, [])
        self.assertFalse(self.env_file.exists())
        self.assertEqual(self.fake.requests, [])

    def test_existing_id_kept_skips_to_login(self):
        self.env_file.write_text("SPOTIFY_CLIENT_ID=" + HEX + "\n", encoding="utf-8")
        self.assertEqual(self.run_wizard([*PL, "y", "n"]), 0, self.out)
        self.assertIn("already saved", self.out)
        self.assertNotIn("Step 2 of 5", self.out)
        self.assertNotIn(setup_wizard.DASHBOARD, self.opened)
        self.assertIn("It works", self.out)

    def test_existing_id_replaced(self):
        self.env_file.write_text("KEEP=1\nSPOTIFY_CLIENT_ID=" + OTHER + "\n", encoding="utf-8")
        self.assertEqual(self.run_wizard([*PL, "y", "y", "", "", HEX]), 0, self.out)
        self.assertEqual(self.env_file.read_text(encoding="utf-8"),
                         "KEEP=1\nSPOTIFY_CLIENT_ID=" + HEX + "\nSAVE_TO=playlist\n")

    def test_environment_variable_wins_and_is_named(self):
        # the test login uses the id that `add` will use later: the one from the environment
        os.environ["SPOTIFY_CLIENT_ID"] = OTHER
        with mock.patch.object(fake_spotify, "CLIENT_ID", OTHER):
            self.assertEqual(self.run_wizard([*PL, "y", "", "", HEX]), 0, self.out)
        self.assertIn("environment variable SPOTIFY_CLIENT_ID is set", self.out)
        self.assertNotIn(OTHER, self.out)
        self.assertEqual(setup_wizard.saved_client_id(self.env_file), HEX)  # the typed id is still saved

    def test_environment_variable_is_what_the_test_checks(self):
        # the fake accepts only HEX; the environment says OTHER -> the test must fail, not pass with the file's id
        os.environ["SPOTIFY_CLIENT_ID"] = OTHER
        self.assertEqual(self.run_wizard([*PL, "y", "", "", HEX]), 1, self.out)
        self.assertNotIn(OTHER, self.out)

    def test_403_explains_premium_and_account(self):
        self.fake.permanent[("GET", "/me/playlists")] = (403, {}, {"error": {"status": 403, "message": "Forbidden"}})
        self.assertEqual(self.run_wizard([*PL, "y", "", "", HEX]), 1)
        self.assertIn("The test didn't work", self.out)
        self.assertIn("no Premium", self.out)

    def test_end_of_input_at_the_id_prompt(self):
        answers = iter([*PL, "y", "", ""])

        def answer(prompt):
            try:
                return next(answers)
            except StopIteration:
                raise EOFError
        with contextlib.redirect_stdout(io.StringIO()):
            code = setup_wizard.run(input_fn=answer, output=lambda *a: None,
                                    settings={"redirect_port": 0, "open_browser": self.browser})
        self.assertEqual(code, 1)
        self.assertFalse(self.env_file.exists())

    def test_busy_port_is_named(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            busy = s.getsockname()[1]
            s.listen()
            self.assertEqual(self.run_wizard([*PL], port=busy), 1)
        self.assertIn(f"Port {busy} is used by another program", self.out)

    def test_german(self):
        i18n.set_language("de")
        self.assertEqual(self.run_wizard([*PL, "j", "", "", HEX]), 0, self.out)
        self.assertIn("Schritt 5 von 5", self.out)
        self.assertIn("Es klappt", self.out)


if __name__ == "__main__":
    unittest.main()
