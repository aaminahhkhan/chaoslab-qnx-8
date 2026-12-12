"""The independent actuator verdict must survive timing and observer controls."""
import unittest

from supervision_audit import assess


def evidence(**changes):
    values = dict(mode="freeze", supervisor_pid=10, robot_pid=20, output_owner_pid=10,
                  fault_before_ns=1_000_000_000, fault_after_ns=1_000_010_000,
                  decision_before_ns=1_030_000_000, decision_after_ns=1_030_001_000,
                  observed_before_ns=1_030_200_000, observed_after_ns=1_030_300_000,
                  release_before_ns=1_330_000_000, before_state="RUNNING",
                  observed_state="SAFE_ESTOP", final_state="SAFE_ESTOP",
                  cause="HEARTBEAT", held_verified=True)
    values.update(changes)
    return values


class IndependentSupervisionTests(unittest.TestCase):
    def test_accepts_conservative_independent_observation_during_hold(self):
        verdict = assess(evidence())
        self.assertEqual(verdict["verdict"], "PASS")
        self.assertAlmostEqual(verdict["upper_ms"], 30.3)

    def test_historical_in_process_stop_is_not_independent(self):
        self.assertEqual(assess(evidence(output_owner_pid=20))["verdict"], "INCONCLUSIVE")

    def test_observation_after_release_is_not_a_pass(self):
        self.assertEqual(assess(evidence(release_before_ns=1_030_250_000))["verdict"], "INCONCLUSIVE")

    def test_definite_overrun_fails_even_if_hold_status_was_unavailable(self):
        verdict = assess(evidence(decision_before_ns=1_051_000_000, decision_after_ns=1_051_001_000,
                                  observed_before_ns=1_051_200_000, observed_after_ns=1_051_300_000,
                                  held_verified=False))
        self.assertEqual(verdict["verdict"], "FAIL")

    def test_clock_uncertainty_crossing_limit_stays_inconclusive(self):
        result = assess(evidence(observed_before_ns=1_049_000_000, observed_after_ns=1_050_010_000))
        self.assertEqual(result["verdict"], "INCONCLUSIVE")

    def test_latch_must_survive_recovery(self):
        self.assertEqual(assess(evidence(final_state="RUNNING"))["verdict"], "FAIL")
