"""R4: the structure check fails on a nine-entry file, an entry without an existing path, a missing field and banned wording."""
import tempfile
import unittest
from pathlib import Path

import redteam_check as rc

ROOT = Path(__file__).resolve().parents[2]


def entry(n, path="README.md", extra=""):
    return f"### {n}. Claim {n}\nObjection: something {extra}\nEvidence: `{path}`\nOpen item or fix: next action\n\n"


class RedteamTests(unittest.TestCase):
    def test_ten_good_entries_pass(self):
        self.assertEqual(rc.check("".join(entry(i) for i in range(1, 11)), ROOT), [])

    def test_nine_entries_fail(self):
        self.assertTrue(rc.check("".join(entry(i) for i in range(1, 10)), ROOT))

    def test_missing_path_fails(self):
        text = "".join(entry(i) for i in range(1, 10)) + entry(10, path="nope/missing.txt")
        self.assertTrue(any("does not exist" in p for p in rc.check(text, ROOT)))

    def test_missing_field_fails(self):
        text = "".join(entry(i) for i in range(1, 10)) + "### 10. Claim\nObjection: x\nEvidence: `README.md`\n"
        self.assertTrue(any("Open item" in p for p in rc.check(text, ROOT)))

    def test_banned_wording_fails(self):
        text = "".join(entry(i) for i in range(1, 10)) + entry(10, extra="the result is proven")
        self.assertTrue(any("claims check" in p for p in rc.check(text, ROOT)))

    def test_real_review_passes(self):
        self.assertEqual(rc.check((ROOT / "evidence" / "redteam_review.md").read_text(), ROOT), [])


if __name__ == "__main__":
    unittest.main()
