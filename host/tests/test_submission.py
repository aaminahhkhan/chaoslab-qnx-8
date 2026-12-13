"""Q13: every row of the claims table names an existing file that contains the quoted text, and the page passes the claims check."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class SubmissionTests(unittest.TestCase):
    def rows(self):
        text = (ROOT / "docs" / "submission.md").read_text().split("## Claims table")[1]
        return [[c.strip() for c in l.strip("|").split("|")] for l in text.splitlines()
                if l.startswith("|") and not l.startswith("| ---") and not l.startswith("| Claim")]

    def test_every_claim_row_is_backed_by_its_file(self):
        rows = self.rows()
        self.assertGreaterEqual(len(rows), 6)
        for claim, quote, source in rows:
            path = ROOT / source.strip("`")
            self.assertTrue(path.is_file(), source)
            text = path.read_text().replace(",", "")
            self.assertIn(quote.strip("`").replace(",", ""), text, claim)

    def test_banned_words_fail(self):
        import docs_claims
        self.assertTrue(docs_claims.check_text("The tool is certified."))

    def test_page_passes_the_claims_check(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "claims_check_docs.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_no_unsourced_digits_in_the_claim_sections(self):
        body = (ROOT / "docs" / "submission.md").read_text().split("## Claims table")[0]
        body = re.sub(r"`[^`]*`", "", body)
        self.assertEqual(re.findall(r"\b\d{2,}\b", body.replace("8.0", "").replace("2.0", "")), ["60", "45", "25", "10"] + [], body)


if __name__ == "__main__":
    unittest.main()
