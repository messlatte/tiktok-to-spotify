import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tiktok_to_spotify import export_reader as er
from tiktok_to_spotify import i18n

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIX = HERE / "fixtures"
SEVEN = {"7000000000000000101", "7000000000000000102", "7000000000000000103", "7000000000000000104",
         "7000000000000000105", "7000000000000000106", "7000000000000000107"}


def favorite_list(*entries):
    return {"Likes and Favorites": {"Favorite Sounds": {"FavoriteSoundList": list(entries)}}}


class MusicIdTest(unittest.TestCase):
    def test_link_shapes(self):
        self.assertEqual(er.music_id_from_link("https://www.tiktokv.com/share/music/7000000000000000101.html"), "7000000000000000101")
        self.assertEqual(er.music_id_from_link("https://www.tiktok.com/music/original-sound-7000000000000000102"), "7000000000000000102")
        self.assertEqual(er.music_id_from_link("https://www.tiktok.com/music/x-7000000000000000102?lang=de"), "7000000000000000102")

    def test_slug_with_digits(self):
        self.assertEqual(er.music_id_from_link("https://www.tiktok.com/music/song-2-7123456789012345678"), "7123456789012345678")

    def test_without_id(self):
        self.assertIsNone(er.music_id_from_link("https://www.tiktok.com/@someone"))
        self.assertIsNone(er.music_id_from_link(""))
        self.assertIsNone(er.music_id_from_link(None))


class ShapesTest(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)

    def check(self, name):
        favorites, without_id = er.read_export(FIX / name)
        self.assertEqual({f["music_id"] for f in favorites}, SEVEN)
        return favorites, without_id

    def test_likes_and_favorites(self):
        self.check("export_likes_and_favorites.json")

    def test_old_activity_shape(self):
        self.check("export_activity_alt.json")

    def test_flat_with_duplicate_and_link_without_id(self):
        favorites, without_id = self.check("export_flat.json")
        self.assertEqual(len(favorites), 7)  # duplicate merged
        self.assertEqual(without_id, 1)  # link without a sound id counted
        self.assertEqual(favorites[0]["music_id"], "7000000000000000101")  # the duplicate has the newest date -> first
        self.assertEqual(favorites[0]["date"], "2025-12-01 10:00:00")
        self.assertEqual([f["date"] for f in favorites], sorted((f["date"] for f in favorites), reverse=True))

    def test_zip_with_decoy_json(self):
        self.check("export.zip")

    def test_folder(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "sub").mkdir()
            (Path(t) / "sub" / "user_data_tiktok.json").write_text((FIX / "export_activity_alt.json").read_text(encoding="utf-8"), encoding="utf-8")
            (Path(t) / "other.json").write_text("{broken", encoding="utf-8")
            favorites, _ = er.read_export(t)
            self.assertEqual({f["music_id"] for f in favorites}, SEVEN)

    def test_recursive_search_unknown_nesting(self):
        data = {"New": {"Somewhere": {"Favorite Sounds": {"FavoriteSoundList": [{"Date": "2025-01-01", "Link": "https://www.tiktok.com/music/a-111222333"}]}}}}
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "x.json"
            p.write_text(json.dumps(data), encoding="utf-8")
            favorites, _ = er.read_export(p)
            self.assertEqual(favorites[0]["music_id"], "111222333")

    def test_flat_list_without_envelope(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "x.json"
            p.write_text(json.dumps({"FavoriteSoundList": [{"Date": "2025-01-01", "Link": "https://www.tiktokv.com/share/music/42.html"}]}), encoding="utf-8")
            self.assertEqual(er.read_export(p)[0][0]["music_id"], "42")

    def test_no_list_is_an_error(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "x.json"
            p.write_text(json.dumps({"Profile": {}}), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                er.read_export(p)
            self.assertIn("Your export contains no saved sounds", str(ctx.exception))

    def test_zip_without_list_is_an_error(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "x.zip"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("a.json", "{}")
            with self.assertRaises(ValueError):
                er.read_export(p)

    def test_only_links_without_id_gives_empty_list(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "x.json"
            p.write_text(json.dumps(favorite_list({"Date": "2025", "Link": "https://www.tiktok.com/@x"})), encoding="utf-8")
            favorites, without_id = er.read_export(p)
            self.assertEqual((favorites, without_id), ([], 1))


class CallTest(unittest.TestCase):
    def run_module(self, data_dir, lang, *args):
        env = dict(os.environ, TTS_DATA_DIR=data_dir, TTS_LANG=lang)
        return subprocess.run([sys.executable, "-m", "tiktok_to_spotify.export_reader", *args], cwd=ROOT, env=env,
                              capture_output=True, text=True, encoding="utf-8")

    def test_writes_favorites_json(self):
        with tempfile.TemporaryDirectory() as t:
            r = self.run_module(t, "en", str(FIX / "export_likes_and_favorites.json"))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("7 saved sounds read", r.stdout)
            self.assertEqual(len(json.loads((Path(t) / "favorites.json").read_text(encoding="utf-8"))), 7)

    def test_german_messages(self):
        with tempfile.TemporaryDirectory() as t:
            r = self.run_module(t, "de", str(FIX / "export_flat.json"))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("7 gespeicherte Sounds gelesen", r.stdout)
            self.assertIn("Hinweis: 1 Eintrag ohne erkennbare Sound-ID übersprungen.", r.stdout)

    def test_english_note_for_skipped_entries(self):
        with tempfile.TemporaryDirectory() as t:
            r = self.run_module(t, "en", str(FIX / "export_flat.json"))
            self.assertIn("Note: 1 entry without a recognizable sound ID skipped.", r.stdout)

    def test_missing_path_exits_1_with_message(self):
        with tempfile.TemporaryDirectory() as t:
            r = self.run_module(t, "en", str(Path(t) / "nope.zip"))
            self.assertEqual(r.returncode, 1)
            self.assertIn("Path not found", r.stderr)
            self.assertFalse((Path(t) / "favorites.json").exists())

    def test_wrong_argument_count_exits_1(self):
        with tempfile.TemporaryDirectory() as t:
            r = self.run_module(t, "en")
            self.assertEqual(r.returncode, 1)
            self.assertIn("Usage:", r.stderr)


if __name__ == "__main__":
    unittest.main()
