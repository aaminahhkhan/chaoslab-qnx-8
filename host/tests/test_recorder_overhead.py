"""Matched recorder on/off stop-latency comparison must fail closed."""
import unittest

import recorder_overhead as ro

R1 = 50.0


def trial(variant, index, latency_ns, width=1000):
    """One trial: fault bracket then a STOP decision latency_ns later (cycle clock == ns, hz 1e9)."""
    t0 = 1_000_000_000 + index * 10_000_000_000
    stop = t0 + 5_000 + latency_ns
    return dict(variant=variant, index=index, hz=1_000_000_000,
                before=(t0, t0, t0 + 100), after=(t0 + 200, t0 + 200, t0 + 300),
                stop=(stop, stop, stop + width), cause=1)


def line(t):
    return ("TRIAL variant=%s index=%d hz=%d before=%d,%d,%d after=%d,%d,%d stop=%d,%d,%d cause=%d"
            % ((t["variant"], t["index"], t["hz"]) + t["before"] + t["after"] + t["stop"] + (t["cause"],)))


def set_of(base_ns, jitter=100_000, n=40, variant="on", extra=0):
    return [trial(variant, i, base_ns + extra + (i % 7) * jitter // 7) for i in range(n)]


class OverheadTests(unittest.TestCase):
    def test_parse_roundtrip_and_strictness(self):
        trials = set_of(20_000_000, n=3)
        parsed = ro.parse_trials("\n".join(line(t) for t in trials) + "\n")
        self.assertEqual(len(parsed), 3)
        self.assertEqual(parsed[0]["variant"], "on")
        self.assertEqual(parsed[1]["stop"], trials[1]["stop"])
        with self.assertRaises(ValueError):
            ro.parse_trials(line(trials[0]) + "\n" + line(trials[0]) + "\n")      # duplicate trial
        with self.assertRaises(ValueError):
            ro.parse_trials("TRIAL variant=maybe index=1\n")
        with self.assertRaises(ValueError):
            ro.parse_trials("noise " + line(trials[0]) + "\n")                     # no substring matching

    def test_matched_runs_pass_with_statistics(self):
        trials = set_of(20_000_000, variant="off") + set_of(20_000_000, variant="on")
        result = ro.analyze(trials, R1)
        self.assertEqual(result["verdict"], "PASS", result)
        for variant in ("on", "off"):
            stats = result["variants"][variant]
            self.assertEqual(stats["n"], 40)
            self.assertTrue(stats["min_ms"] <= stats["median_ms"] <= stats["p95_ms"] <= stats["max_ms"])
            self.assertEqual(stats["r1_fail"], 0)
        self.assertLess(result["median_diff_ci_ms"][1], 1.0)

    def test_overhead_above_threshold_fails(self):
        trials = set_of(20_000_000, variant="off") + set_of(20_000_000, variant="on", extra=3_000_000)
        result = ro.analyze(trials, R1)
        self.assertEqual(result["verdict"], "FAIL")
        self.assertGreater(result["median_diff_ci_ms"][0], 1.0)

    def test_any_r1_violation_fails_whatever_the_difference(self):
        trials = set_of(20_000_000, variant="off") + set_of(20_000_000, variant="on")
        trials[5] = trial("on", 5, 60_000_000)
        result = ro.analyze(trials, R1)
        self.assertEqual(result["verdict"], "FAIL")
        self.assertEqual(result["variants"]["on"]["r1_fail"], 1)

    def test_too_few_trials_is_inconclusive(self):
        trials = set_of(20_000_000, n=10, variant="off") + set_of(20_000_000, n=10, variant="on")
        self.assertEqual(ro.analyze(trials, R1)["verdict"], "INCONCLUSIVE")

    def test_missing_variant_is_inconclusive(self):
        self.assertEqual(ro.analyze(set_of(20_000_000), R1)["verdict"], "INCONCLUSIVE")

    def test_interval_straddling_r1_is_inconclusive(self):
        trials = set_of(20_000_000, variant="off") + set_of(20_000_000, variant="on")
        trials[3] = trial("on", 3, 49_990_000, width=100_000)       # bracket crosses 50 ms
        self.assertEqual(ro.analyze(trials, R1)["verdict"], "INCONCLUSIVE")

    def test_cause_other_than_heartbeat_is_not_a_clean_pass(self):
        trials = set_of(20_000_000, variant="off") + set_of(20_000_000, variant="on")
        trials[2] = dict(trials[2], cause=2)
        self.assertEqual(ro.analyze(trials, R1)["verdict"], "INCONCLUSIVE")


class ThreeVariantTests(unittest.TestCase):
    def three(self, ring_extra=0, on_extra=0):
        return (set_of(20_000_000, variant="off") + set_of(20_000_000, variant="ring", extra=ring_extra)
                + set_of(20_000_000, variant="on", extra=on_extra))

    def test_ring_only_variant_parses_and_is_compared_with_off(self):
        parsed = ro.parse_trials("\n".join(line(t) for t in set_of(20_000_000, n=2, variant="ring")) + "\n")
        self.assertEqual(parsed[0]["variant"], "ring")
        result = ro.analyze(self.three(), R1)
        self.assertEqual(result["verdict"], "PASS", result)
        self.assertEqual(set(result["comparisons"]), {"ring", "on"})

    def test_overhead_in_the_ring_alone_fails(self):
        result = ro.analyze(self.three(ring_extra=3_000_000), R1)
        self.assertEqual(result["verdict"], "FAIL")
        self.assertGreater(result["comparisons"]["ring"][0], 1.0)
        self.assertLess(result["comparisons"]["on"][1], 1.0)

    def test_overhead_only_with_drain_fails_and_names_the_variant(self):
        result = ro.analyze(self.three(on_extra=3_000_000), R1)
        self.assertEqual(result["verdict"], "FAIL")
        self.assertIn("on", " ".join(result["notes"]))


if __name__ == "__main__":
    unittest.main()
