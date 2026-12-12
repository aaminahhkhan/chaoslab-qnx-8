"""S4: terminal live view. Built only from the raw ledger; drops and INCONCLUSIVE are shown, never hidden."""
import json
import re
import tempfile
import unittest
from pathlib import Path

import liveview as lv
import rules as rl

ROOT = Path(__file__).resolve().parents[2]
TARGET = rl.load(ROOT / "targets" / "navmotor.toml")


def row(i, build, r1="PASS", r2="N/A", act="PASS", lat=20.0, error=""):
    return dict(scenario_id=i, build=build, fault="kill", load="none", jitter_us=0, R1=r1, R2=r2,
                actuator_R1=act, stop_latency_ms=lat, error=error)


def run_dir(rows, partial="", cases=4, complete=False):
    d = Path(tempfile.mkdtemp())
    (d / "predeclared.json").write_text(json.dumps(dict(
        seed=1, builds=["motor_buggy", "motor_fixed"], cases=[["kill", "none", 0], ["freeze", "p10", 0]] * 2)))
    (d / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + partial)
    if complete:
        (d / "completion.json").write_text("{}")
    return d


class SnapshotTests(unittest.TestCase):
    def snap(self, rows, **kw):
        return lv.snapshot(run_dir(rows, **kw), TARGET, cases=4)

    def test_counts_and_lights_per_rule(self):
        s = self.snap([row(0, "motor_buggy", "FAIL", lat=95.0), row(1, "motor_buggy", "FAIL", lat=96.0),
                       row(0, "motor_fixed", lat=20.0), row(1, "motor_fixed", "INCONCLUSIVE", error="x", lat=None)])
        buggy, fixed = s["builds"]["motor_buggy"], s["builds"]["motor_fixed"]
        self.assertEqual((buggy["done"], fixed["done"]), (2, 2))
        self.assertEqual(buggy["rules"]["R1"]["counts"], {"PASS": 0, "FAIL": 2, "INCONCLUSIVE": 0})
        self.assertEqual(fixed["rules"]["R1"]["last"], "INCONCLUSIVE")
        self.assertEqual(fixed["rules"]["R1"]["counts"]["INCONCLUSIVE"], 1)

    def test_gauge_margin_is_limit_minus_latency_and_negative_when_over(self):
        s = self.snap([row(0, "motor_buggy", "FAIL", lat=94.59), row(0, "motor_fixed", lat=30.79)])
        self.assertAlmostEqual(s["builds"]["motor_buggy"]["gauge"]["margin_ms"], 50 - 94.59, places=6)
        self.assertAlmostEqual(s["builds"]["motor_fixed"]["gauge"]["margin_ms"], 50 - 30.79, places=6)
        self.assertEqual(s["builds"]["motor_fixed"]["gauge"]["limit_ms"], 50)

    def test_histogram_counts_every_measured_latency_including_overflow(self):
        s = self.snap([row(i, "motor_buggy", "FAIL", lat=v) for i, v in enumerate((5.0, 45.0, 49.9, 120.0))])
        h = s["builds"]["motor_buggy"]["histogram"]
        self.assertEqual(sum(h["counts"]) + h["overflow"], 4)
        self.assertEqual(h["overflow"], 1)

    def test_drop_counter_counts_missing_evidence_and_is_never_omitted(self):
        s = self.snap([row(0, "motor_fixed"), row(1, "motor_fixed", "INCONCLUSIVE", error="no probe", lat=None)])
        self.assertEqual(s["drops"]["evidence_missing"], 1)
        self.assertEqual(self.snap([row(0, "motor_fixed")])["drops"]["evidence_missing"], 0)
        self.assertIn("recorder_ring", s["drops"])

    def test_partial_last_line_is_reported_not_parsed(self):
        s = self.snap([row(0, "motor_fixed")], partial='{"scenario_id": 1, "build": "motor_f')
        self.assertEqual(s["builds"]["motor_fixed"]["done"], 1)
        self.assertEqual(s["partial_line"], True)

    def test_running_trial_comes_from_the_predeclared_scenario(self):
        s = self.snap([row(0, "motor_buggy", "FAIL", lat=95.0)])
        self.assertEqual(s["builds"]["motor_buggy"]["running"], {"index": 1, "fault": "freeze", "load": "p10", "jitter_us": 0})
        done = self.snap([row(i, b) for b in ("motor_buggy", "motor_fixed") for i in range(4)], complete=True)
        self.assertIsNone(done["builds"]["motor_fixed"]["running"])
        self.assertTrue(done["complete"])

    def test_unknown_verdict_values_count_as_inconclusive(self):
        s = self.snap([row(0, "motor_fixed", r1="MAYBE")])
        self.assertEqual(s["builds"]["motor_fixed"]["rules"]["R1"]["counts"]["INCONCLUSIVE"], 1)

    def test_no_ledger_yet(self):
        d = Path(tempfile.mkdtemp())
        (d / "predeclared.json").write_text(json.dumps(dict(seed=1, builds=["motor_buggy"], cases=[])))
        self.assertEqual(lv.snapshot(d, TARGET, cases=4)["builds"]["motor_buggy"]["done"], 0)


class RenderTests(unittest.TestCase):
    def frame(self, rows, color=False, **kw):
        s = lv.snapshot(run_dir(rows, **kw), TARGET, cases=4)
        return lv.render(s, TARGET, color=color)

    def test_frame_has_every_panel(self):
        text = self.frame([row(0, "motor_buggy", "FAIL", lat=94.59), row(0, "motor_fixed", lat=30.79)])
        for needle in ("R1", "R2", "actuator_R1", "margin", "limit 50", "histogram", "timeline", "dropped", "motor_buggy",
                       "motor_fixed", "planted bug", "FAIL", "PASS", "-44.59", "+19.21"):
            self.assertIn(needle, text)

    def test_zero_drops_are_still_printed(self):
        self.assertRegex(self.frame([row(0, "motor_fixed")]), r"evidence missing: 0")

    def test_inconclusive_is_visible_in_the_frame(self):
        text = self.frame([row(0, "motor_fixed", "INCONCLUSIVE", error="no probe", lat=None)])
        self.assertIn("INCONCLUSIVE", text)
        self.assertRegex(text, r"evidence missing: 1")

    def test_color_off_has_no_escape_codes_and_color_on_marks_fail_red(self):
        rows = [row(0, "motor_buggy", "FAIL", lat=94.59)]
        self.assertNotIn("\x1b[", self.frame(rows))
        self.assertIn("\x1b[31m", self.frame(rows, color=True))

    def test_lines_fit_the_terminal_width(self):
        text = self.frame([row(0, "motor_buggy", "FAIL", lat=94.59), row(0, "motor_fixed", lat=30.79)])
        self.assertLessEqual(max(len(re.sub(r"\x1b\[[0-9;]*m", "", l)) for l in text.splitlines()), 100)

    def test_over_limit_latency_is_marked_over(self):
        self.assertIn("OVER", self.frame([row(0, "motor_buggy", "FAIL", lat=94.59)]))


if __name__ == "__main__":
    unittest.main()


class CliTests(unittest.TestCase):
    def test_live_once_prints_a_frame_from_a_run_directory(self):
        import contextlib, io
        import chaoslab_cli
        d = run_dir([row(0, "motor_buggy", "FAIL", lat=94.59)])
        (d / "rules.toml").write_bytes((ROOT / "targets" / "navmotor.toml").read_bytes())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = chaoslab_cli.main(["live", "--run", str(d), "--once"])
        self.assertEqual(code, 0)
        self.assertIn("margin -44.59", out.getvalue())

    def test_live_on_a_missing_run_exits_three(self):
        import chaoslab_cli
        self.assertEqual(chaoslab_cli.main(["live", "--run", "/no/such/run", "--once"]), 3)

    def test_declared_overhead_margin_is_the_threshold_the_analysis_uses(self):
        import inspect
        import recorder_overhead
        self.assertEqual(inspect.signature(recorder_overhead.analyze).parameters["threshold_ms"].default, 1.0)
