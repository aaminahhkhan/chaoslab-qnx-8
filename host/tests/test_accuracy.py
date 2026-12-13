import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # importable when run from the repository root too

from accuracy_stats import binomial_interval, paired_test, quantile_ci, zero_failure_upper
from clock_quality import fit
from d1_calibration import DELAYS, read_reference, summarize
from verdict_report import assess, build_report, lint
from trace_watchdog import stages


class StatisticsTests(unittest.TestCase):
    def test_zero_event_bound(self):
        self.assertAlmostEqual(zero_failure_upper(40), 0.0721575245)
        with self.assertRaises(ValueError):
            zero_failure_upper(0)

    def test_binomial_interval_covers_boundary(self):
        self.assertAlmostEqual(binomial_interval(0, 10)[1], 1 - 0.025 ** 0.1)
        self.assertAlmostEqual(binomial_interval(10, 10)[0], 0.025 ** 0.1)

    def test_tail_minimum_and_constant_bootstrap(self):
        summary = quantile_ci([3.0] * 40, 0.99, draws=100)
        self.assertEqual(summary["tail_minimum_n"], 299)
        self.assertFalse(summary["tail_sample_supported"])
        self.assertEqual(summary["ci95"], [3.0, 3.0])

    def test_sign_flip_controls(self):
        self.assertEqual(paired_test([1, 2, 3], [1, 2, 3])["p_value"], 1)
        self.assertEqual(paired_test([0] * 6, [1] * 6)["p_value"], 2 / 64)


class ClockTests(unittest.TestCase):
    def test_trace_stages_require_a_unique_chain(self):
        states = [(5, 0, "THREADY"), (12, 1, "THRUNNING")]
        self.assertEqual(stages(0, 15, [4], states, 1), (4, 1, 7, 3))
        self.assertIsNone(stages(0, 15, [3, 4], states, 1))
        self.assertIsNone(stages(0, 15, [4], [(5, 0, "THNANOSLEEP"), *states], 1))

    def test_known_drift_and_offset_with_brackets(self):
        origin, offset = 9_000_000_000, 300_000_000
        probes = []
        for step in range(64):
            delta = step * 10_000_000
            center = origin + offset + delta * 98 // 100
            probes.append((center - 40_000, origin + delta, center + 40_000))
        report = fit(probes, draws=100)
        self.assertAlmostEqual(report["host_per_guest_rate"], 0.98)
        self.assertAlmostEqual(report["host_offset_at_guest_origin_ms"], 293.6)
        self.assertEqual(report["brackets_missed"], 0)
        self.assertIsNotNone(report["rate_ci95"])

    def test_invalid_brackets_and_limited_samples(self):
        with self.assertRaises(ValueError):
            fit([(9, 1, 8), (11, 2, 12), (13, 3, 14)])
        self.assertIsNone(fit([(1, 10, 2), (3, 20, 4), (5, 30, 6)])["rate_ci95"])

    def test_affine_fit_with_missed_brackets_is_rejected(self):
        probes = [(i * 20_000, i * 10_000, i * 20_000 + 20) for i in range(64)]
        before, guest, after = probes[25]
        probes[25] = (before + 2500, guest, after + 2500)
        self.assertEqual(fit(probes, draws=100)["alignment_status"], "rejected_affine_fit")


class CalibrationTests(unittest.TestCase):
    def test_delivery_and_overshoot_are_separate(self):
        lines = []
        origin = 0
        for delay in sorted(DELAYS):
            for trial in range(1, 11):
                lines.extend([f"D1 {delay} {trial}", "t_ns,event,a,b",
                              f"{origin + 2000000},MARKER,1,{origin + 1000000}",
                              f"{origin + (delay + 4) * 1000000},STOP,1,0"])
                origin += 1000000000
        measurements = read_reference("\n".join(lines))
        result = summarize(measurements)["20"]
        self.assertEqual(result["end_to_end_observed_range_ms"], [3, 3])
        self.assertEqual(result["median_marker_delivery_ms"]["estimate"], 1)
        self.assertEqual(result["median_timer_overshoot_ms"]["estimate"], 2)
        with self.assertRaises(ValueError):
            read_reference("\n".join(lines[:-1]))


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{"scenario_id": str(i), "R1": "PASS", "R2": "N/A",
                      "stop_latency_ms": "10"} for i in range(6)]
        self.manifest = {"requested_trials": 6}

    def test_missing_calibration_withholds_pass(self):
        report = build_report(self.rows, self.manifest, {}, "digest", [])
        self.assertIn("WITHHELD", report)
        self.assertNotIn("PASS", report)
        self.assertIn("Clopper", report)

    def test_match_requires_complete_evidence_and_safe_margin(self):
        cal = {"schema": "chaoslab-d1-v1", "campaign_sha256": "digest", "status": "matched",
               "validated_rules": {"R1": {"error_bound_ms": 1.0}}}
        self.assertEqual(assess(self.rows, "R1", self.manifest, cal, "digest")["verdict"], "PASS")
        self.assertEqual(assess(self.rows[:-1], "R1", self.manifest, cal, "digest")["verdict"], "WITHHELD")
        cal["validated_rules"]["R1"]["error_bound_ms"] = 45
        self.assertEqual(assess(self.rows, "R1", self.manifest, cal, "digest")["verdict"], "WITHHELD")

    def test_bad_verdict_rejected_and_linter(self):
        self.rows[0]["stop_latency_ms"] = "51"
        with self.assertRaises(ValueError):
            assess(self.rows, "R1", self.manifest, {}, "digest")
        self.assertEqual(len(lint("Guaranteed\nLatency 12 ms")), 2)
        self.assertEqual(lint("Latency 12 ms, 95% bootstrap CI [10, 14] ms."), [])


if __name__ == "__main__":
    unittest.main()
