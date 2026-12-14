"""Timing-probe summaries: clock disagreement across vCPUs and stop results by load class. Host-only analysis of saved files; it makes no verdict."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

import probe_summary as ps

HEADER = "source_cpu,target_cpu,actual_source_cpu,actual_target_cpu,start_before_ns,start_cycles,start_after_ns,end_before_ns,end_cycles,end_after_ns,cycles_per_sec"


def samples(extra_cycles_ns=0, flip_cpu=False):
    """A tidy ledger: 10 samples per pair, 20 ms waits, clocks agreeing exactly (hz = 1 GHz so cycles are nanoseconds)."""
    lines = [HEADER]
    t = 1_000_000_000
    for s in (0, 1):
        for d in (0, 1):
            for i in range(10):
                actual_s = 1 - s if (flip_cpu and (s, d, i) == (0, 1, 3)) else s
                lines.append(f"{s},{d},{actual_s},{d},{t},{t},{t + 10},{t + 20_000_100},{t + 20_000_100 + (extra_cycles_ns if (s, d, i) == (0, 1, 5) else 0)},{t + 20_000_110},1000000000")
                t += 40_000_000
    return "\n".join(lines) + "\n"


def write_dir(text):
    d = Path(tempfile.mkdtemp())
    (d / "samples.csv").write_text(text)
    return d


class CrossCpuTests(unittest.TestCase):
    def test_pairs_are_summarised_with_median_and_range(self):
        s = ps.cross_cpu_pairs(write_dir(samples()) / "samples.csv")
        self.assertEqual(sorted(s), ["0->0", "0->1", "1->0", "1->1"])
        self.assertEqual(s["0->1"]["n"], 10)
        self.assertEqual(s["0->1"]["min_ns"], s["0->1"]["max_ns"])

    def test_negative_control_a_damaged_ledger_is_refused(self):
        good = ps.check_ledger(write_dir(samples()) / "samples.csv")
        self.assertTrue(good["passed"])
        wrong = ps.check_ledger(write_dir(samples(extra_cycles_ns=30_000_000)) / "samples.csv")
        self.assertFalse(wrong["passed"])

    def test_negative_control_a_sample_measured_on_the_wrong_vcpu_is_an_error_not_a_pass(self):
        with self.assertRaises(ps.ProbeError):
            ps.check_ledger(write_dir(samples(flip_cpu=True)) / "samples.csv")

    def test_a_pair_difference_is_reported_against_the_spread_inside_the_same_vcpu_pairs(self):
        s = ps.cross_cpu_pairs(write_dir(samples(extra_cycles_ns=5_000_000)) / "samples.csv")
        verdict = ps.drift_reading(s)
        self.assertIn("exceeds", verdict)
        self.assertIn("no difference", ps.drift_reading(ps.cross_cpu_pairs(write_dir(samples()) / "samples.csv")))


def row(build, load, jitter, stop="PASS", lat=20.0):
    return dict(build=build, load=load, jitter_us=jitter, stop=stop, stop_latency_ms=lat)


class LoadClassTests(unittest.TestCase):
    def ledger(self, rows):
        d = Path(tempfile.mkdtemp())
        p = d / "results.jsonl"
        p.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return p

    def test_trials_are_split_by_load_class_and_late_stops_are_counted(self):
        rows = [row("fast", "none", 100), row("fast", "none", 200, "FAIL", 70.0), row("fast", "p49", 100), row("fast", "p49", 300, "FAIL", 400.0),
                row("slow", "p49", 100, "FAIL", 95.0)]
        out = ps.by_load_class(self.ledger(rows), "fast")
        self.assertEqual(out["none"], dict(n=2, failed=1, late=1, errored=0, upper95=out["none"]["upper95"]))
        self.assertEqual(out["p49"]["n"], 2)
        self.assertEqual(out["p49"]["late"], 1)
        self.assertNotIn("slow", json.dumps(out))

    def test_an_errored_trial_is_counted_and_not_dropped(self):
        rows = [row("fast", "p10", 1, stop="INCONCLUSIVE", lat=None)]
        out = ps.by_load_class(self.ledger(rows), "fast")
        self.assertEqual(out["p10"]["n"], 1)
        self.assertEqual(out["p10"]["errored"], 1)


if __name__ == "__main__":
    unittest.main()
