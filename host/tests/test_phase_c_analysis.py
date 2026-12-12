import unittest

from phase_c_analysis import classify_pairs, find_boundary, reduce_counterexample


class AdaptiveBoundary(unittest.TestCase):
    def test_recovers_planted_boundary_and_retains_every_probe(self):
        result = find_boundary(0, 9900, lambda jitter: "FAIL" if jitter >= 4310 else "PASS")
        self.assertEqual((result["passing"], result["failing"]), (4309, 4310))
        self.assertEqual(result["status"], "BRACKETED")
        self.assertEqual(len(result["probes"]), len({p["jitter_us"] for p in result["probes"]}))

    def test_inconclusive_sample_prevents_claiming_boundary(self):
        result = find_boundary(0, 10, lambda jitter: {0: "PASS", 10: "FAIL"}.get(jitter, "ERROR"))
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertEqual((result["passing"], result["failing"]), (0, 10))

    def test_load_and_jitter_require_independent_observations(self):
        samples = [
            {"scenario_id": "39", "fault": "freeze", "load": "p49x2", "jitter_us": "9900", "R1": "FAIL"},
            {"scenario_id": "36", "fault": "freeze", "load": "none", "jitter_us": "9900", "R1": "FAIL"},
            {"scenario_id": "4", "fault": "freeze", "load": "none", "jitter_us": "0", "R1": "FAIL"},
        ]
        result = reduce_counterexample(samples, samples[0])
        self.assertEqual(result["final"]["scenario_id"], "4")
        self.assertTrue(result["at_domain_floor"])
        self.assertEqual(len(result["probes"]), 3)


def row(number, verdict, *, load="none"):
    return {"scenario_id": str(number), "fault": "freeze", "load": load,
            "jitter_us": "0", "R1": verdict}


class MutationEvidence(unittest.TestCase):
    def test_paired_detection_tracks_errors_and_missing_controls(self):
        outcome = classify_pairs([row(0, "PASS"), row(1, "ERROR")],
                                 [row(0, "FAIL"), row(1, "FAIL"), row(2, "FAIL")])
        self.assertEqual(outcome["status"], "DETECTED")
        self.assertEqual(outcome["counts"], {"DETECTED": 1, "INCONCLUSIVE": 2})
        self.assertFalse(outcome["all_controls_valid"])

    def test_control_failure_is_never_counted_as_mutant_detection(self):
        outcome = classify_pairs([row(0, "FAIL")], [row(0, "FAIL")])
        self.assertEqual(outcome["status"], "INCONCLUSIVE")
        self.assertEqual(outcome["counts"], {"CONTROL_FAIL": 1})

    def test_wrong_scenario_and_duplicate_ids_are_rejected(self):
        with self.assertRaises(ValueError):
            classify_pairs([row(0, "PASS")], [row(0, "FAIL", load="p49")])
        with self.assertRaises(ValueError):
            classify_pairs([row(0, "PASS"), row(0, "PASS")], [row(0, "FAIL")])
