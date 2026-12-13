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
        self.assertEqual((errors[0]["variant"], errors[0]["index"]), ("on", 2))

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


class ErrorDetailTests(unittest.TestCase):
    LINE = ("TRIAL_ERROR variant=off index=163 status=1 FIXTURE_ERROR not_running_at_fault mode=2 cause=1 "
            "stop_mono_ns=36427640375711 now_mono_ns=36430008002485  sup.log: x")

    def test_an_error_line_keeps_mode_cause_and_how_long_before_the_check_the_stop_happened(self):
        trials, errors = ow.split_raw(raw(range(1, 3)) + "\n" + self.LINE)
        self.assertEqual(len(errors), 1)
        e = errors[0]
        self.assertEqual((e["variant"], e["index"], e["mode"], e["cause"]), ("off", 163, 2, 1))
        self.assertEqual(e["stop_before_check_ms"], 2367.626774)

    def test_an_error_without_the_new_fields_is_kept_with_none(self):
        _, errors = ow.split_raw("TRIAL_ERROR variant=on index=5 status=1 FIXTURE_ERROR not_running_at_fault")
        self.assertEqual(errors, [{"variant": "on", "index": 5, "mode": None, "cause": None, "stop_before_check_ms": None}])

    def test_the_analysis_lists_every_error_with_its_cause_name(self):
        original = ow.split_raw(raw(range(1, 3)) + "\n" + self.LINE)
        out = ow.analyses(original, ow.split_raw(raw(range(1, 2))), 2)
        self.assertEqual([(e["index"], e["cause_name"]) for e in out["error_details"]], [(163, "heartbeat lost")])

    def test_the_cause_names_are_the_programs_own(self):
        self.assertEqual(ow.CAUSE_NAMES[1], "heartbeat lost")
        self.assertEqual(ow.CAUSE_NAMES[2], "command lost")


if __name__ == "__main__":
    unittest.main()
