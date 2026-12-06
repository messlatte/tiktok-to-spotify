"""English and German catalogs must stay in step: same files, same keys, same {placeholders} per key."""
import json
import re
import unittest
from pathlib import Path

LOCALES = Path(__file__).resolve().parent.parent / "tiktok_to_spotify" / "locales"
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def load(lang, name):
    return json.loads((LOCALES / lang / name).read_text(encoding="utf-8"))


def placeholders(value):
    return set(PLACEHOLDER.findall(value))


class LocalesTest(unittest.TestCase):
    def test_both_languages_have_the_same_files(self):
        en = sorted(p.name for p in (LOCALES / "en").glob("*.json"))
        de = sorted(p.name for p in (LOCALES / "de").glob("*.json"))
        self.assertTrue(en)
        self.assertEqual(en, de)

    def test_every_json_parses(self):
        for lang in ("en", "de"):
            for path in sorted((LOCALES / lang).glob("*.json")):
                with self.subTest(file=f"{lang}/{path.name}"):
                    self.assertIsInstance(json.loads(path.read_text(encoding="utf-8")), dict)

    def test_same_keys_and_placeholders(self):
        for path in sorted((LOCALES / "en").glob("*.json")):
            name = path.name
            if not (LOCALES / "de" / name).exists():
                continue  # reported by the file test
            en, de = load("en", name), load("de", name)
            with self.subTest(file=name):
                self.assertEqual(sorted(en), sorted(de), "keys differ")
                for key in en:
                    a, b = en[key], de[key]
                    if isinstance(a, dict) or isinstance(b, dict):
                        self.assertIsInstance(a, dict, f"{name}:{key} is a plural object only in German")
                        self.assertIsInstance(b, dict, f"{name}:{key} is a plural object only in English")
                        self.assertEqual(sorted(a), sorted(b), f"{name}:{key} plural sub-keys differ")
                        for sub in a:
                            self.assertEqual(placeholders(a[sub]), placeholders(b[sub]), f"{name}:{key}.{sub}")
                    else:
                        self.assertIsInstance(a, str, f"{name}:{key}")
                        self.assertIsInstance(b, str, f"{name}:{key}")
                        self.assertEqual(placeholders(a), placeholders(b), f"{name}:{key}")


if __name__ == "__main__":
    unittest.main()
