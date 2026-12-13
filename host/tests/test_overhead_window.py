"""The window analyses keep every trial and error, and an error keeps a verdict at INCONCLUSIVE."""
import unittest

import overhead_window as ow


def line(variant, index, stop_ns=26_000_000):
    b = 1_000_000_000 * index
    return (f"TRIAL variant={variant} index={index} hz=1000000000 before={b},{b},{b} after={b + 1000},{b + 1000},{b + 1000} "
            f"stop={b + stop_ns},{b + stop_ns},{b + stop_ns} cause=1")


def raw(indexes, error=None):
    rows = [line(v, i) for i in indexes for v in ("off", "on", "ring")]
    if error:
        rows.append(f"TRIAL_ERROR variant={error[0]} index={error[1]} status=1 FIXTURE_ERROR")
    return "\n".join(rows)


class WindowTests(unittest.TestCase):
    def test_split_counts_trials_and_errors(self):
        trials, errors = ow.split_raw(raw(range(1, 4), ("on", 2)))
        self.assertEqual(len(trials), 9)
        self.assertEqual(errors, [{"variant": "on", "index": 2}])

    def test_three_analyses_and_nothing_dropped(self):
        original = ow.split_raw(raw(range(1, 41), ("off", 5)) + "\n" + "TRIAL_ERROR variant=on index=35 status=1 x")
        rerun = ow.split_raw(raw(range(31, 41)))
        out = ow.analyses(original, rerun, 31)
        self.assertEqual(out["A_original_all"]["errors"], 2)
        self.assertEqual(out["A_original_all"]["n"], {"off": 40, "on": 40, "ring": 40})
        self.assertEqual(out["B_original_before_window"]["n"]["on"], 30)
        self.assertEqual(out["B_original_before_window"]["errors"], 1)          # the early error stays
        self.assertEqual(out["C_before_window_plus_rerun"]["n"]["on"], 40)
        self.assertEqual(out["C_before_window_plus_rerun"]["errors"], 1)
        self.assertEqual(out["original_window_alone"]["errors"], 1)
        self.assertEqual(out["rerun_alone"]["errors"], 0)

    def test_any_error_blocks_a_pass(self):
        clean = ow.split_raw(raw(range(1, 41)))
        out = ow.analyses(clean, clean, 31)
        self.assertEqual(out["C_before_window_plus_rerun"]["verdict"], "PASS")
        bad = ow.split_raw(raw(range(1, 41), ("ring", 3)))
        self.assertEqual(ow.analyses(bad, clean, 31)["C_before_window_plus_rerun"]["verdict"], "INCONCLUSIVE")

    def test_low_latency_trials_are_listed(self):
        trials, _ = ow.split_raw(line("off", 1, 15_000_000) + "\n" + line("on", 1))
        self.assertEqual(ow.low_latency(trials), [{"variant": "off", "index": 1, "stop_ms": 15.0}])


if __name__ == "__main__":
    unittest.main()
