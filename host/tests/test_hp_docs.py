"""The text about the real PC must say three plain things and must never rank the two targets. Reads files only."""
from pathlib import Path
import hashlib
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "host"))
sys.path.insert(0, str(ROOT / "host" / "tests"))
import compare_targets
import wording_guard

PAGES = ["evidence/hardware/HP_REAL_HARDWARE.md", "evidence/hardware/vm_vs_hp.md", "evidence/hardware/README_HP_wording.md"]


class HpDocsTests(unittest.TestCase):
    def text(self, rel):
        return (ROOT / rel).read_text()

    def test_every_page_says_real_hardware_vm_timing_and_the_slow_clock(self):
        for rel in PAGES:
            t = self.text(rel).lower()
            with self.subTest(page=rel):
                self.assertRegex(t, r"real (hardware|pc)", rel)
                self.assertRegex(t, r"vm timing|virtual-machine timing|virtual machine timing", rel)
                self.assertRegex(t, r"real-time clock chip|rtc", rel)           # the PC clock is judged against its own clock chip
                self.assertRegex(t, r"laptop's monotonic clock.{0,80}(fast|wrong|off)", rel)   # and the old figure is explained as a laptop clock error

    def test_no_page_still_says_the_pc_clock_is_slow_as_a_fact(self):
        for rel in PAGES:
            with self.subTest(page=rel):
                t = self.text(rel).lower()
                for m in re.finditer(r"5 to 7 percent slow|5 to 7% slow", t):
                    window = t[max(0, m.start() - 200): m.end() + 200]
                    self.assertRegex(window, r"wrong|artefact|artifact|error of the laptop|laptop's monotonic|withdrawn|not the pc", rel)

    def test_no_page_ranks_the_targets(self):
        for rel in PAGES:
            with self.subTest(page=rel):
                self.assertEqual(compare_targets.ranking_words(self.text(rel)), [])

    def test_no_file_under_evidence_hardware_has_a_banned_word(self):
        for path in sorted((ROOT / "evidence/hardware").rglob("*")):
            if path.suffix in (".md", ".txt", ".json", ".log", ".out", ".sh", ".ps1") and path.is_file():
                with self.subTest(file=str(path.relative_to(ROOT))):
                    self.assertEqual(wording_guard.flagged(path.read_text(errors="replace")), [], path)

    def test_the_scanner_catches_a_word_from_its_list(self):   # negative control with a neutral word
        extra = {hashlib.sha256(b"zebra").hexdigest()}
        self.assertEqual(wording_guard.flagged("shown to a zebra", extra), [(1, "zebra")])
        self.assertEqual(wording_guard.flagged("an aim, said, and paid", extra), [])


if __name__ == "__main__":
    unittest.main()
