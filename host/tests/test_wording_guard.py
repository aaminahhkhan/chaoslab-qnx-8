"""No tracked text file (except the saved failing-test outputs under evidence/red) contains a word from the hashed banned list,
and no test file spells such a word out. The list itself is only hashes (wording_guard.py)."""
import hashlib
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import wording_guard

SKIP_DIRS = ("evidence/red/",)
SKIP_SUFFIX = (".tar", ".gz", ".jpg", ".png", ".img", ".bin", ".o", ".pyc")


def repo_files():
    if (ROOT / ".git").exists():
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True).stdout
        names = [n for n in out.decode().split("\0") if n]
    else:                                   # an exported copy (git archive) has no .git folder
        names = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file()]
    return [n for n in sorted(names) if not n.startswith(SKIP_DIRS) and not n.endswith(SKIP_SUFFIX) and "__pycache__" not in n]


class WordingGuardTests(unittest.TestCase):
    maxDiff = None

    def test_no_repository_file_contains_a_banned_word(self):
        problems = []
        for name in repo_files():
            path = ROOT / name
            if not path.is_file():
                continue
            try:
                text = path.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                continue
            problems += [f"{name}:{number}: word hash {wording_guard.digest(token)[:10]}" for number, token in wording_guard.flagged(text)]   # the word itself is never printed
        self.assertEqual(problems, [])

    def test_the_scanner_flags_a_word_from_its_extra_list(self):          # negative control with a neutral word
        extra = {hashlib.sha256(b"zebra").hexdigest()}
        self.assertEqual(wording_guard.flagged("a Zebra here\nnone", extra), [(1, "Zebra")])
        self.assertEqual(wording_guard.flagged("a zebra-crossing", extra), [(1, "zebra-crossing")])
        self.assertEqual(wording_guard.flagged("zebras and 3zebra9", extra), [])     # whole tokens only

    def test_the_stored_list_has_hashes_only(self):
        self.assertTrue(wording_guard.BANNED_SHA256)
        for value in wording_guard.BANNED_SHA256:
            self.assertRegex(value, r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
