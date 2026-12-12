"""M7 acceptance: a motor main loop starved by load must be visible to the R2 rule."""
import unittest

from limits import R2_NS
from matrix import evaluate

T0 = 1_000_000_000
LOAD_START = 200_000_000
LOAD_END = 2_100_000_000


def trial(extra=()):
    rows = [
        (100_000_000, "MARKER", 101, 100_000_000),
        (150_000_000, "RESUME", 0, 0),
        (LOAD_START + 5_000_000, "TICK_LATE", 0, 700_000),
        (T0, "MARKER", 1, T0),
        (T0 + 20_000_000, "STOP", 1, 30_000_000),
        (T0 + 500_000_000, "TICK_LATE", 0, 900_000),
        (LOAD_END, "MARKER", 102, LOAD_END),
        *extra,
    ]
    text = "t_ns,event,a,b\n" + "".join(f"{t},{e},{a},{b}\n" for t, e, a, b in sorted(rows))
    terminal = (f"motor replied: status=0 value={len(rows)}\nfault kill applied, t0={T0}\n"
                f"Load interval: start_ns={LOAD_START} end_ns={LOAD_END - 1000}\n")
    return evaluate(text, terminal, 1)


class MainLoopLateness(unittest.TestCase):
    def test_starved_main_loop_fails_r2_even_when_watchdog_ticks_are_on_time(self):
        result = trial([(T0 + 800_000_000, "MAIN_LATE", 0, 600_000_000)])
        self.assertEqual(result["R2"], "FAIL")
        self.assertAlmostEqual(result["max_main_late_ms"], 600.0)
        self.assertLess(result["max_tick_late_ms"], 1.0)

    def test_main_loop_at_the_limit_passes_and_is_reported(self):
        result = trial([(T0 + 800_000_000, "MAIN_LATE", 0, R2_NS)])
        self.assertEqual(result["R2"], "PASS")
        self.assertEqual(result["max_main_late_ms"], R2_NS / 1e6)
        result = trial([(T0 + 800_000_000, "MAIN_LATE", 0, R2_NS + 1)])
        self.assertEqual(result["R2"], "FAIL")

    def test_main_loop_wakes_before_the_load_window_are_not_scored(self):
        result = trial([(LOAD_START - 10_000_000, "MAIN_LATE", 0, 600_000_000)])
        self.assertEqual(result["R2"], "PASS")
        self.assertIsNone(result["max_main_late_ms"])

    def test_missing_main_loop_samples_are_reported_as_missing(self):
        result = trial()
        self.assertEqual(result["R2"], "PASS")
        self.assertIsNone(result["max_main_late_ms"])


class MutantAcceptance(unittest.TestCase):
    def test_m7_requires_main_loop_evidence_and_scores_it_against_r2(self):
        from p7_matrix import m7_rules
        with self.assertRaises(ValueError):
            m7_rules(dict(R1="PASS", R2="PASS", max_main_late_ms=None, error=""))
        self.assertEqual(m7_rules(dict(R1="PASS", R2="FAIL", max_main_late_ms=600.0, error="")),
                         ["PASS", "FAIL"])


if __name__ == "__main__":
    unittest.main()
