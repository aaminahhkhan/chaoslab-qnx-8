"""R8: the workflow calls the suite and the claims script and prints the skip count; the claims script fails on an overclaim."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import docs_claims

ROOT = Path(__file__).resolve().parents[2]


class CiTests(unittest.TestCase):
    def setUp(self):
        self.ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()

    def test_workflow_runs_suite_and_claims_check(self):
        self.assertIn("python3 -m unittest discover -s tests", self.ci)
        self.assertIn("scripts/claims_check_docs.py", self.ci)

    def test_skip_count_is_printed(self):
        self.assertIn("SKIPPED TESTS", self.ci)

    def test_workflow_cannot_pass_on_a_failed_suite(self):
        self.assertIn("grep -q '^OK'", self.ci)


class DocsClaimsTests(unittest.TestCase):
    def test_overclaims_fail(self):
        for text in ("The result is proven.", "It is certified.", "Timing is guaranteed.", "It always stops.", "The WCET is 3 ms."):
            self.assertTrue(docs_claims.check_text(text), text)

    def test_negated_statements_pass(self):
        for text in ("ChaosLab is not a certified tool.", "No WCET claim is made.", "This is never guaranteed."):
            self.assertEqual(docs_claims.check_text(text), [], text)

    def test_code_blocks_are_skipped(self):
        self.assertEqual(docs_claims.check_text("```\nalways\n```\n"), [])

    def test_script_exits_nonzero_on_a_bad_document(self):
        d = Path(tempfile.mkdtemp())
        (d / "README.md").write_text("It is proven correct.\n")
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "claims_check_docs.py"), str(d)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_the_real_documents_pass(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "claims_check_docs.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main()
