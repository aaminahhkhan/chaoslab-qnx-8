"""Public documents: plain wording, no internal work-item codes, the caveats stated where a reader first meets the claim."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import wording_guard
PUBLIC = [ROOT / "README.md"] + sorted((ROOT / "docs").glob("*.md")) + sorted((ROOT / "evidence" / "hardware").glob("*.md"))
CODES = re.compile(r"\b(D7|C-2|C-8|C-9|Q5)\b")
# Internal work-item names a stranger cannot look up. R1 and R2 are rule names and H1 is the heater program; they are explained where used.
ITEM_CODES = re.compile(r"\b(D\d|C-\d+|Q\d{1,2}|R[3-9]\d?|A\d|S[1-3])\b")
FINDING_ID = re.compile(r"\bC-\d+\b")     # code-review finding ids, defined in evidence/c_audit/review.md and cited from the c_audit and c28 notes
FINDINGS_OK = ("evidence/c_audit/", "evidence/c28/")
EXPLAINED_ELSEWHERE = ("evidence/hardware/", "evidence/red/", "evidence/c_mutation/")   # hardware folder belongs to another session; red outputs and mutant ids are named files


class WordingTests(unittest.TestCase):
    maxDiff = None

    def test_no_internal_item_codes_in_public_documents(self):
        for doc in PUBLIC:
            self.assertEqual(CODES.findall(doc.read_text()), [], doc.name)

    def test_no_work_item_codes_in_readmes_and_evidence_notes(self):
        docs = [ROOT / "README.md"] + sorted((ROOT / "docs").glob("*.md")) + sorted((ROOT / "evidence").glob("*.md")) \
            + sorted((ROOT / "evidence").glob("*/README*")) + sorted((ROOT / "evidence").glob("*/*.md"))
        hits = []
        for doc in docs:
            rel = str(doc.relative_to(ROOT))
            if rel.startswith(EXPLAINED_ELSEWHERE):
                continue
            for n, line in enumerate(doc.read_text().splitlines(), 1):
                if rel.startswith(FINDINGS_OK):
                    line = FINDING_ID.sub("", line)
                hits += [f"{rel}:{n}: {m}" for m in ITEM_CODES.findall(line)]
        self.assertEqual(hits, [])

    def test_no_entry_form_page_in_docs(self):
        self.assertFalse((ROOT / "docs" / "submission.md").exists())
        self.assertTrue((ROOT / "docs" / "summary.md").is_file())
        self.assertNotRegex((ROOT / "docs" / "summary.md").read_text(), r"(?m)^Category:")

    def test_the_report_module_has_a_plain_name(self):
        self.assertTrue((ROOT / "host" / "verdict_report.py").is_file())
        self.assertFalse((ROOT / "host" / "judge_report.py").exists())
        self.assertEqual(wording_guard.flagged((ROOT / "host" / "verdict_report.py").read_text()), [])

    def test_readme_says_where_the_blind_hit_is_soft(self):
        text = (ROOT / "README.md").read_text()
        self.assertRegex(text, r"(?i)blind target[^\n]*set to FAIL after")

    def test_tutorial_starts_with_a_path_that_needs_no_qnx(self):
        text = (ROOT / "README.md").read_text()
        head = text.split("## Test your own process in ten steps")[1][:700]
        self.assertIn("No QNX", head)
        self.assertIn("./chaoslab view", head)

    def test_summary_table_heading_says_what_is_checked(self):
        text = (ROOT / "docs" / "summary.md").read_text()
        self.assertIn("each table row's quote is checked against its file", text)
        self.assertNotIn("Every number above and in the README comes from a saved file", text)

    def test_soak_row_gives_the_total_and_sits_next_to_the_caught_row(self):
        rows = [l for l in (ROOT / "docs" / "summary.md").read_text().splitlines() if l.startswith("| ")]
        caught = next(i for i, l in enumerate(rows) if l.startswith("| VM soak: planted bug caught"))
        fixed = next(i for i, l in enumerate(rows) if l.startswith("| VM soak: fixed build"))
        self.assertEqual(fixed, caught + 1)
        self.assertIn("400 trials", rows[fixed])

    def test_the_withdrawn_slow_clock_finding_is_not_repeated(self):
        """The PC clock was checked against the PC's own real-time clock chip and agrees to about 0.3 percent; the earlier 5 to 7 percent
        came from the laptop's own monotonic clock running fast. No public document may repeat the withdrawn figure as a finding."""
        for doc in [ROOT / "README.md"] + sorted((ROOT / "docs").glob("*.md")):
            text = doc.read_text()
            self.assertNotRegex(text, r"5 to 7 percent", doc.name)
            self.assertNotRegex(text, r"4 to 5 percent", doc.name)


if __name__ == "__main__":
    unittest.main()
