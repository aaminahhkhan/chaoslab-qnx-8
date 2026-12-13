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


class StaleClaimTests(unittest.TestCase):
    """A sentence saying a piece of work is not done must fail once the repository holds that work's evidence."""
    STALE = ("Real-hardware campaigns are not done yet.",
             "Real-hardware results are not recorded yet.",
             "Next: real-hardware campaigns on a desktop PC.",
             "A longer soak run is still to do.",
             "The soak run has not been run yet.",
             "The blind target has not been run yet.")
    FINE = ("Real-hardware results are in evidence/hardware.", "Hardware timing is not VM timing.",
            "The soak run is described below.")

    def test_stale_claims_fail_when_the_evidence_exists(self):
        for text in self.STALE:
            self.assertTrue(docs_claims.check_stale(text, {"hardware", "soak", "blind"}), text)

    def test_a_done_topic_listed_under_a_what_is_next_heading_fails(self):
        text = "## What is next\n\nReal-hardware campaigns on a desktop PC booted from USB, a longer soak run, and more blind targets.\n\n## Other\n\nThe soak run is described below.\n"
        self.assertEqual([n for n, _ in docs_claims.check_stale(text, {"hardware", "soak", "blind"})], [3])

    def test_the_same_sentences_are_fine_when_the_work_is_really_missing(self):
        for text in self.STALE:
            self.assertEqual(docs_claims.check_stale(text, set()), [], text)

    def test_ordinary_sentences_pass(self):
        for text in self.FINE:
            self.assertEqual(docs_claims.check_stale(text, {"hardware", "soak", "blind"}), [], text)

    def test_topics_come_from_evidence_files_on_disk(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(docs_claims.done_topics(d), set())
            (Path(d) / "evidence" / "soak").mkdir(parents=True)
            (Path(d) / "evidence" / "soak" / "summary.txt").write_text("x")
            self.assertEqual(docs_claims.done_topics(d), {"soak"})

    def test_the_repository_documents_have_no_stale_claim(self):
        for f in docs_claims.targets(ROOT):
            self.assertEqual(docs_claims.check_stale(f.read_text(), docs_claims.done_topics(ROOT)), [], str(f))


if __name__ == "__main__":
    unittest.main()
