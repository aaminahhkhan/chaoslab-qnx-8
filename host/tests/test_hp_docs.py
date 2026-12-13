"""The text about the real PC must say three plain things and must never rank the two targets. Reads files only."""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "host"))
import compare_targets

PAGES = ["evidence/hardware/HP_REAL_HARDWARE.md", "evidence/hardware/vm_vs_hp.md", "evidence/hardware/README_HP_wording.md"]
BANNED = re.compile(r"\b(judges?|contest|hackathon|AI|LLM|Claude|Anthropic)\b")


class HpDocsTests(unittest.TestCase):
    def text(self, rel):
        return (ROOT / rel).read_text()

    def test_every_page_says_real_hardware_vm_timing_and_the_slow_clock(self):
        for rel in PAGES:
            t = self.text(rel).lower()
            with self.subTest(page=rel):
                self.assertRegex(t, r"real (hardware|pc)", rel)
                self.assertRegex(t, r"vm timing|virtual-machine timing|virtual machine timing", rel)
                self.assertRegex(t, r"5 to 7 percent slow|5 to 7% slow", rel)

    def test_no_page_ranks_the_targets(self):
        for rel in PAGES:
            with self.subTest(page=rel):
                self.assertEqual(compare_targets.ranking_words(self.text(rel)), [])

    def test_no_file_under_evidence_hardware_mentions_the_contest_or_ai(self):
        for path in sorted((ROOT / "evidence/hardware").rglob("*")):
            if path.suffix in (".md", ".txt", ".json", ".log", ".out", ".sh", ".ps1") and path.is_file():
                with self.subTest(file=str(path.relative_to(ROOT))):
                    self.assertIsNone(BANNED.search(path.read_text(errors="replace")), path)

    def test_the_scanner_catches_a_banned_word(self):   # negative control
        self.assertIsNotNone(BANNED.search("shown to the judges"))
        self.assertIsNotNone(BANNED.search("made with AI help"))
        self.assertIsNone(BANNED.search("an aim, said, and paid"))


if __name__ == "__main__":
    unittest.main()
