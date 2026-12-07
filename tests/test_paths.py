"""Where settings and data live: TTS_* variables first, then the per-user folder, then a source checkout. One place,
used for reading and writing. Nothing here reads a real .env or token: every folder is a temp folder."""
import builtins
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tiktok_to_spotify import i18n, paths, setup_wizard, spotify_add


class PlaceBase(unittest.TestCase):
    """A fake checkout (pyproject.toml next to the package), a fake user folder, and no TTS_ENV_FILE / TTS_DATA_DIR."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / "checkout"
        self.user = base / "user"
        self.root.mkdir()
        self.user.mkdir()
        (self.root / "pyproject.toml").write_text("[project]\n", encoding="utf-8")  # no .git: like a ZIP download
        for target, value in ((paths, "ROOT"),):
            patcher = mock.patch.object(target, value, self.root)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.dict(os.environ, {"TTS_STATE_DIR": str(self.user)})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("TTS_ENV_FILE", None)
        os.environ.pop("TTS_DATA_DIR", None)

    def make_checkout_files(self):
        (self.root / ".env").write_text("SAVE_TO=show\n", encoding="utf-8")
        (self.root / "data").mkdir()


class CheckoutTest(PlaceBase):
    def test_pyproject_toml_next_to_the_package_makes_a_checkout_with_or_without_git(self):
        self.assertFalse((self.root / ".git").exists())
        self.assertEqual(paths.checkout_dir(), self.root, "a ZIP download from GitHub has no .git")
        (self.root / ".git").mkdir()  # a clone
        self.assertEqual(paths.checkout_dir(), self.root)
        (self.root / ".git").rmdir()
        (self.root / ".git").write_text("gitdir: elsewhere", encoding="utf-8")  # a git worktree: .git is a file
        self.assertEqual(paths.checkout_dir(), self.root)

    def test_an_installed_wheel_has_no_pyproject_toml_so_it_is_not_a_checkout(self):
        (self.root / ".git").mkdir()  # even a .git around it does not matter
        (self.root / "pyproject.toml").unlink()
        self.assertIsNone(paths.checkout_dir())

    def test_a_zip_download_uses_its_dot_env_and_data_and_names_the_cmd_starter(self):
        self.make_checkout_files()
        self.assertEqual(spotify_add.env_file(), self.root / ".env")
        self.assertEqual(paths.data_dir(), self.root / "data")
        self.assertEqual(i18n.default_command(windows=True, msys=False), ".\\tiktok-to-spotify.cmd")
        self.assertEqual(i18n.default_command(windows=False, msys=False), "./tiktok-to-spotify")


class SettingsPlaceTest(PlaceBase):
    def test_tts_env_file_always_wins_even_if_it_does_not_exist(self):
        self.make_checkout_files()
        (self.user / "settings.env").write_text("x=1\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"TTS_ENV_FILE": str(self.user / "elsewhere.env")}):
            self.assertEqual(spotify_add.env_file(), self.user / "elsewhere.env")

    def test_user_folder_file_first(self):
        self.make_checkout_files()
        (self.user / "settings.env").write_text("x=1\n", encoding="utf-8")
        self.assertEqual(spotify_add.env_file(), self.user / "settings.env")

    def test_checkout_dot_env_when_the_user_folder_has_none(self):
        self.make_checkout_files()
        self.assertEqual(spotify_add.env_file(), self.root / ".env")

    def test_nothing_exists_the_user_folder_file_is_the_new_place(self):
        self.assertEqual(spotify_add.env_file(), self.user / "settings.env")

    def test_a_dot_env_next_to_an_installed_package_is_not_a_checkout_file(self):
        self.make_checkout_files()
        (self.root / "pyproject.toml").unlink()
        self.assertEqual(spotify_add.env_file(), self.user / "settings.env")

    def test_empty_tts_env_file_counts_as_not_set(self):
        with mock.patch.dict(os.environ, {"TTS_ENV_FILE": ""}):
            self.assertEqual(spotify_add.env_file(), self.user / "settings.env")

    def test_a_write_goes_to_the_place_that_is_read_and_starts_from_the_template(self):
        spotify_add.env_file().parent.mkdir(parents=True, exist_ok=True)
        setup_wizard.write_env_value(spotify_add.env_file(), "SAVE_TO", "playlist")
        new = self.user / "settings.env"
        self.assertTrue(new.is_file())
        template = setup_wizard.settings_template()
        self.assertTrue(template.startswith("# Client ID of your own Spotify developer app"))
        self.assertEqual(new.read_text(encoding="utf-8"), template.replace("SAVE_TO=liked", "SAVE_TO=playlist"))
        self.assertEqual(spotify_add.read_save_to(), spotify_add.PLAYLIST)
        self.assertEqual(spotify_add.env_file(), new, "the next read finds the same file")

    def test_an_existing_checkout_file_is_written_in_place(self):
        self.make_checkout_files()
        setup_wizard.write_env_value(spotify_add.env_file(), "SPOTIFY_CLIENT_ID", "abc")
        self.assertEqual((self.root / ".env").read_text(encoding="utf-8"), "SAVE_TO=show\nSPOTIFY_CLIENT_ID=abc\n")
        self.assertFalse((self.user / "settings.env").exists())

    def test_the_checkout_file_is_never_opened_when_tts_env_file_is_set(self):
        self.make_checkout_files()
        guarded = (self.root / ".env").resolve()
        real_open, real_read_text, real_path_open = builtins.open, Path.read_text, Path.open

        def is_guarded(p):
            try:
                return Path(p).resolve() == guarded
            except (TypeError, ValueError, OSError):
                return False

        def fail(*a, **k):
            raise AssertionError("the checkout .env was opened")

        def open_(file, *a, **k):
            return fail() if is_guarded(file) else real_open(file, *a, **k)

        def read_text(self_, *a, **k):
            return fail() if is_guarded(self_) else real_read_text(self_, *a, **k)

        def path_open(self_, *a, **k):
            return fail() if is_guarded(self_) else real_path_open(self_, *a, **k)

        mine = self.user / "mine.env"
        with mock.patch.dict(os.environ, {"TTS_ENV_FILE": str(mine)}), mock.patch.object(builtins, "open", open_), \
                mock.patch.object(Path, "read_text", read_text), mock.patch.object(Path, "open", path_open):
            self.assertEqual(spotify_add.read_save_to(), spotify_add.LIKED)  # no file yet: the default
            with self.assertRaises(spotify_add.SpotifyError):
                spotify_add.read_client_id()
            setup_wizard.write_env_value(spotify_add.env_file(), "SAVE_TO", "playlist")
            setup_wizard.write_client_id(spotify_add.env_file(), "cid")
            self.assertEqual(spotify_add.read_save_to(), spotify_add.PLAYLIST)
            self.assertEqual(spotify_add.read_client_id(), "cid")
        self.assertEqual((self.root / ".env").read_text(encoding="utf-8"), "SAVE_TO=show\n", "and never written")


class DataPlaceTest(PlaceBase):
    def test_tts_data_dir_wins(self):
        self.make_checkout_files()
        (self.user / "data").mkdir()
        with mock.patch.dict(os.environ, {"TTS_DATA_DIR": str(self.user / "x")}):
            self.assertEqual(paths.data_dir(), self.user / "x")
            self.assertEqual(paths.page_path(), self.user / "x" / "review.html")

    def test_user_folder_data_first(self):
        self.make_checkout_files()
        (self.user / "data").mkdir()
        self.assertEqual(paths.data_dir(), self.user / "data")

    def test_checkout_data_when_the_user_folder_has_none(self):
        self.make_checkout_files()
        self.assertEqual(paths.data_dir(), self.root / "data")

    def test_nothing_exists_the_user_folder_is_the_new_place(self):
        self.assertEqual(paths.data_dir(), self.user / "data")

    def test_checkout_data_is_ignored_when_this_is_not_a_checkout(self):
        self.make_checkout_files()
        (self.root / "pyproject.toml").unlink()
        self.assertEqual(paths.data_dir(), self.user / "data")

    def test_a_file_called_data_is_not_a_data_folder(self):
        (self.root / "data").write_text("x", encoding="utf-8")
        self.assertEqual(paths.data_dir(), self.user / "data")


class TokenPlaceTest(PlaceBase):
    def test_token_stays_outside_both_default_data_folders(self):
        self.assertEqual(spotify_add.token_path(self.root / "data"), self.user / "spotify_token.json")
        self.assertEqual(spotify_add.token_path(self.user / "data"), self.user / "spotify_token.json")
        other = Path(self.tmp.name) / "tests-data"
        self.assertEqual(spotify_add.token_path(other), other / "spotify_token.json")


class CommandNameTest(PlaceBase):
    def test_installed_package_says_tiktok_to_spotify(self):
        (self.root / "pyproject.toml").unlink()
        self.assertEqual(i18n.default_command(), "tiktok-to-spotify")

    def test_checkout_keeps_the_launcher_names(self):
        self.assertEqual(i18n.default_command(windows=True, msys=False), ".\\tiktok-to-spotify.cmd")
        self.assertEqual(i18n.default_command(windows=True, msys=True), "./tiktok-to-spotify")  # Git Bash
        self.assertEqual(i18n.default_command(windows=False, msys=False), "./tiktok-to-spotify")

    def test_texts_name_the_command_the_module_decided_on(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)
        self.assertIn(i18n.COMMAND, i18n.t("cli.no_page_yet"))


class TemplateTest(unittest.TestCase):
    def test_package_template_equals_the_repository_example(self):
        example = paths.ROOT / ".env.example"
        if not example.is_file():
            self.skipTest("not running from a checkout")
        self.assertEqual(setup_wizard.settings_template(), example.read_text(encoding="utf-8-sig"),
                         "tiktok_to_spotify/settings_template.txt is a copy of .env.example: keep them equal")


if __name__ == "__main__":
    unittest.main()
