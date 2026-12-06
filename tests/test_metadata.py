"""Runs the Node tests (tests/node/metadata.test.mjs): captcha stop, 3-failures stop, resuming, retry."""
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


class MetadataNodeTests(unittest.TestCase):
    def test_node_tests(self):
        r = subprocess.run(["node", "--test", str(HERE / "node" / "metadata.test.mjs")], capture_output=True, text=True,
                           encoding="utf-8", timeout=300, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"(?m)^\S+ fail 0$")
        print("\n".join(z for z in r.stdout.splitlines() if " pass " in z or " fail " in z))


if __name__ == "__main__":
    unittest.main()
