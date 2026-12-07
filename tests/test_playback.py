"""Review page: volume slider and one-song-at-a-time rule. Structure here, behaviour in a real Chrome
(tests/node/playback.test.mjs and tests/node/language.test.mjs)."""
import shutil
import subprocess
import unittest
from pathlib import Path

from tiktok_to_spotify import review_page as page

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


class StructureTest(unittest.TestCase):
    def test_slider_present_and_spotify_listener_before_the_first_player(self):
        item = {"music_id": "a", "category": "check", "reason": {"code": "upload_mapped", "params": {}}, "candidate":
                {"spotify_id": "A" * 22, "title": "S", "artists": ["B"], "album": None, "year": None, "has_data": True},
                "tiktok": {"title": "t", "authorName": "x", "original": True, "duration": 20, "audio_file": "yes", "cover_file": None}}
        h = page.build_page([item], set())
        self.assertIn('<input id="volume" type="range"', h)
        self.assertIn('<output id="volume-value"', h)
        self.assertLess(h.index("addEventListener('message'"), h.index("<audio"))
        # Spotify players only on click: on 2026-12-06 Spotify answered ~600 players at once with 429
        self.assertNotIn("<iframe", h)
        self.assertIn('class="spotify-load" data-sid="' + "A" * 22 + '"', h)


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class BrowserTest(unittest.TestCase):
    def run_node(self, name):
        r = subprocess.run(["node", "--test", str(HERE / "node" / name)], capture_output=True, text=True,
                           encoding="utf-8", timeout=300, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"(?m)^\S+ fail 0$")

    def test_playback_in_the_browser(self):
        self.run_node("playback.test.mjs")

    def test_language_in_the_browser(self):
        self.run_node("language.test.mjs")

    def test_one_at_a_time_in_the_browser(self):
        self.run_node("review_flow.test.mjs")

    def test_pasted_song_against_the_real_review_server(self):
        self.run_node("review_server_flow.test.mjs")


if __name__ == "__main__":
    unittest.main()
