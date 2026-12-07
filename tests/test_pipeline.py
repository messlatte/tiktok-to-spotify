import sys
import tempfile
import unittest
from pathlib import Path

from tiktok_to_spotify import pipeline


class StepsTest(unittest.TestCase):
    def test_five_steps_in_order_without_the_review_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / "user_data.json"
            export.write_text("{}", encoding="utf-8")
            steps = pipeline.steps(export)
        modules = [argv[2] if argv[0] == sys.executable else Path(argv[1]).name for _, argv in steps]
        self.assertEqual(modules, ["tiktok_to_spotify.export_reader", "tiktok_metadata.mjs",
                                   "tiktok_to_spotify.spotify_pages", "tiktok_to_spotify.classify",
                                   "tiktok_to_spotify.review_page"])
        self.assertEqual(steps[0][1][-1], str(export.resolve()))
        self.assertFalse(any("launcher" in " ".join(argv) for _, argv in steps))

    def test_flags_go_to_the_tiktok_step_only(self):
        steps = pipeline.steps("x.json", refetch=True, accept_missing=True)
        self.assertEqual(steps[1][1][-2:], ["--refetch", "--accept-missing"])
        for i in (0, 2, 3, 4):
            self.assertNotIn("--refetch", steps[i][1])


if __name__ == "__main__":
    unittest.main()
