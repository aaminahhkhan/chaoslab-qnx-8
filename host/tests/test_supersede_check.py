"""A5: a report that shows a candidate PASS on fewer trials than the gate must be marked SUPERSEDED."""
import json
import tempfile
import unittest
from pathlib import Path

import supersede_check as sc


def verdict_dir(root, name, verdicts, cases):
    d = root / name
    d.mkdir(parents=True)
    (d / "suite-verdict.json").write_text(json.dumps(dict(verdicts=verdicts, cases=cases, exit_code=1)))
    (d / "report.md").write_text("report")
    return d


class SupersedeCheckTests(unittest.TestCase):
    def test_a_candidate_pass_below_the_gate_is_listed_until_marked(self):
        root = Path(tempfile.mkdtemp())
        old = verdict_dir(root, "old", {"bug": "FAIL", "fix": "PASS"}, 10)
        self.assertEqual(sc.unmarked(root), [old])
        sc.mark(old, "new_run_dir")
        self.assertEqual(sc.unmarked(root), [])
        self.assertIn("new_run_dir", (old / "SUPERSEDED.md").read_text())

    def test_reports_that_are_fine_are_not_listed(self):
        root = Path(tempfile.mkdtemp())
        verdict_dir(root, "enough", {"bug": "FAIL", "fix": "PASS"}, 30)
        verdict_dir(root, "inconclusive", {"bug": "FAIL", "fix": "INCONCLUSIVE"}, 10)
        verdict_dir(root, "no_pass", {"bug": "FAIL"}, 10)
        self.assertEqual(sc.unmarked(root), [])

    def test_unreadable_verdict_file_is_reported_not_skipped(self):
        root = Path(tempfile.mkdtemp())
        bad = root / "bad"
        bad.mkdir()
        (bad / "suite-verdict.json").write_text("{not json")
        self.assertEqual(sc.unmarked(root), [bad])

    def test_gate_comes_from_the_runs_own_rules_file(self):
        root = Path(tempfile.mkdtemp())
        d = verdict_dir(root, "strict", {"bug": "FAIL", "fix": "PASS"}, 40)
        run = d / "supervised_d7_x"
        run.mkdir()
        (run / "rules.toml").write_text("[campaign]\nmin_trials = 50\n")
        self.assertEqual(sc.unmarked(root), [d])


if __name__ == "__main__":
    unittest.main()
