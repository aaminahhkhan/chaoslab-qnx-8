"""Plan Q7: the drift summary on synthetic ledgers (no guest, no verdict)."""
import unittest

import soak_summary as ss

RULES = ["stop", "no_false_trip"]


def row(build, i, fail=False, latency=20.0, error=None):
    return {"build": build, "scenario_id": i, "stop": "FAIL" if fail else "PASS", "no_false_trip": "PASS",
            "stop_latency_ms": latency, "error": error}


class SoakTests(unittest.TestCase):
    def test_stable_run_shows_no_drift(self):
        rows = [row("b", i, latency=20 + (i % 5) * 0.1) for i in range(80)]
        out = ss.summarize(rows, RULES)["b"]
        self.assertEqual(out["first_quarter"]["n"], 20)
        self.assertEqual(out["last_quarter"]["n"], 20)
        self.assertTrue(out["failure_rate_intervals_overlap"])
        self.assertEqual(out["drift"], "none seen in this run (not proof)")

    def test_failures_only_late_are_flagged(self):
        rows = [row("b", i, fail=(i >= 60)) for i in range(80)]    # last quarter: all fail
        out = ss.summarize(rows, RULES)["b"]
        self.assertEqual(out["first_quarter"]["fails"], 0)
        self.assertEqual(out["last_quarter"]["fails"], 20)
        self.assertFalse(out["failure_rate_intervals_overlap"])
        self.assertEqual(out["drift"], "seen")

    def test_a_latency_shift_is_flagged(self):
        rows = [row("b", i, latency=20.0 if i < 40 else 28.0) for i in range(80)]
        out = ss.summarize(rows, RULES)["b"]
        self.assertGreater(out["median_latency_shift_ms"]["last_minus_first"], 5)
        self.assertEqual(out["drift"], "seen")

    def test_errors_are_counted_not_dropped(self):
        rows = [row("b", i, error="ssh died" if i % 10 == 0 else None) for i in range(80)]
        out = ss.summarize(rows, RULES)["b"]
        self.assertEqual(out["errors_total"], 8)
        self.assertEqual(out["first_quarter"]["errors"], 2)
        self.assertEqual(out["last_quarter"]["errors"], 2)
        self.assertEqual(out["first_quarter"]["n"], 20)             # errored trials stay in the quarter's count

    def test_too_few_trials_are_not_assessed(self):
        out = ss.summarize([row("b", i) for i in range(30)], RULES)["b"]
        self.assertIn("not assessed", out["drift"])

    def test_builds_are_summarised_separately(self):
        rows = [row("a", i) for i in range(40)] + [row("c", i, fail=True) for i in range(40)]
        out = ss.summarize(rows, RULES)
        self.assertEqual(out["a"]["first_quarter"]["fails"], 0)
        self.assertEqual(out["c"]["first_quarter"]["fails"], 10)


if __name__ == "__main__":
    unittest.main()
