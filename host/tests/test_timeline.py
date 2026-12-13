"""S3: counterexample selection, timeline extraction, replay count and rendering from raw evidence."""
import json
import tempfile
import unittest
from pathlib import Path

import claims_lint
import chaoslab_cli
import timeline as tl
from limits import LIMITS_SHA256

T0 = 50_000_000_000


def make_trial(root, build, index, stop_ms, with_marker=True, stop=True, t0=T0, extra_marker=False):
    d = Path(root) / "trials" / build / f"{index:03d}"
    d.mkdir(parents=True)
    rows = [(t0 - 500_000_000 + i * 10_000_000, "CMD_RX", i, 0) for i in range(49)]
    rows.append((t0 - 900_000_000, "RESUME", 0, 0))
    if with_marker:
        rows.append((t0 + 40_000, "MARKER", 1, t0))
    if extra_marker:
        rows.append((t0 + 60_000, "MARKER", 1, t0 + 5))
    if stop:
        rows.append((t0 + int(stop_ms * 1e6), "STOP", 0, 100_000_000))
    rows.sort()
    (d / "motor.csv").write_text("t_ns,event,a,b\n" + "".join(f"{t},{e},{a},{b}\n" for t, e, a, b in rows))
    (d / "terminal.log").write_text(
        f"motor replied: status=0 value={len(rows)}\nFAULT_CLOCK hz=1000000000 before={t0},{t0},{t0} after={t0},{t0},{t0}\n"
        f"fault kill applied to pid 5 (kill() returned 0), t0={t0}\n"
        f"ACTUATOR owner=1 count=1 cause=2 hz=1000000000 before={t0 + 36_000_000} cycles=1 after=1 observed=1\n")
    (d / "clocks.json").write_text("{}")
    return d


def make_run(buggy_ms=98.0, fixed_ms=22.0, n=3, bad_ids=()):
    run = Path(tempfile.mkdtemp()) / "supervised_d7_t"
    run.mkdir()
    rows = []
    for build, ms in (("motor_buggy", buggy_ms), ("motor_fixed", fixed_ms)):
        for i in range(n):
            make_trial(run, build, i, ms)
            rows.append(dict(scenario_id=i, build=build, fault="kill", load="none", jitter_us=i * 100,
                             limits_sha256=LIMITS_SHA256, R1="FAIL" if ms > 50 else "PASS", R2="N/A",
                             actuator_R1="PASS", error="", stop_latency_ms=ms))
    (run / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (run / "predeclared.json").write_text(json.dumps(dict(seed=5, builds=["motor_buggy", "motor_fixed"])))
    return run


def make_replay(fails=10, total=10, fault="kill", load="none", jitter=100, sha=LIMITS_SHA256):
    run = Path(tempfile.mkdtemp()) / "supervised_d7_replay"
    run.mkdir()
    rows = []
    for build in ("motor_buggy", "motor_fixed"):
        for i in range(total):
            bad = build == "motor_buggy" and i < fails
            rows.append(dict(scenario_id=i, build=build, fault=fault, load=load, jitter_us=jitter, limits_sha256=sha,
                             R1="FAIL" if build == "motor_buggy" and bad else "PASS" if build == "motor_fixed" else "PASS",
                             R2="N/A", actuator_R1="PASS", error=""))
    (run / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return run


class TrialTests(unittest.TestCase):
    def test_events_are_relative_to_fault_onset(self):
        root = tempfile.mkdtemp()
        trial = tl.load_trial(make_trial(root, "motor_buggy", 0, 98.0))
        self.assertEqual(trial["fault_onset_ns"], T0)
        self.assertAlmostEqual(trial["stop_ms"], 98.0, places=3)
        self.assertAlmostEqual(trial["marker_ms"], 0.04, places=3)
        self.assertAlmostEqual(trial["actuator_ms"], 36.0, places=3)
        self.assertEqual(len(trial["commands_ms"]), 49)
        self.assertLess(max(trial["commands_ms"]), 0)         # commands stopped before the fault
        self.assertEqual(trial["last_command_age_ms"], round(-max(trial["commands_ms"]), 3))

    def test_missing_duplicate_or_inconsistent_evidence_is_rejected(self):
        root = tempfile.mkdtemp()
        for name, kwargs in (("no marker", dict(with_marker=False)), ("two markers", dict(extra_marker=True)),
                             ("no stop", dict(stop=False))):
            with self.assertRaises(ValueError, msg=name):
                tl.load_trial(make_trial(tempfile.mkdtemp(), "motor_buggy", 0, 98.0, **kwargs))
        d = make_trial(root, "motor_buggy", 1, 98.0)
        (d / "terminal.log").write_text((d / "terminal.log").read_text().replace(f"t0={T0}", f"t0={T0 + 1}"))
        with self.assertRaises(ValueError):
            tl.load_trial(d)
        d = make_trial(root, "motor_buggy", 2, 98.0)
        (d / "motor.csv").write_text("t,e\n")
        with self.assertRaises(ValueError):
            tl.load_trial(d)


class CounterexampleTests(unittest.TestCase):
    def test_selects_a_failing_buggy_trial_and_the_same_scenario_fixed_trial(self):
        run = make_run()
        cx = tl.select_counterexample(run)
        self.assertEqual(cx["scenario_id"], 0)
        self.assertEqual(cx["scenario"], {"fault": "kill", "load": "none", "jitter_us": 0})
        self.assertTrue(cx["buggy_trial"].endswith("trials/motor_buggy/000"))
        self.assertTrue(cx["fixed_trial"].endswith("trials/motor_fixed/000"))
        self.assertEqual(cx["limits_sha256"], LIMITS_SHA256)
        self.assertEqual(len(cx["ledger_sha256"]), 64)

    def test_no_failing_buggy_trial_means_no_counterexample(self):
        with self.assertRaises(ValueError):
            tl.select_counterexample(make_run(buggy_ms=20.0))

    def test_fixed_trial_must_pass(self):
        with self.assertRaises(ValueError):
            tl.select_counterexample(make_run(fixed_ms=80.0))


class ReplayCountTests(unittest.TestCase):
    def cx(self):
        return {"scenario": {"fault": "kill", "load": "none", "jitter_us": 100}, "limits_sha256": LIMITS_SHA256,
                "rules_sha256": None, "rule": "R1", "planted_build": "motor_buggy", "candidate_build": "motor_fixed"}

    def test_counts_failures_of_the_same_scenario(self):
        self.assertEqual(tl.replay_count(make_replay(), self.cx()),
                         {"buggy_fail": 10, "buggy_total": 10, "fixed_pass": 10, "fixed_total": 10})
        self.assertEqual(tl.replay_count(make_replay(fails=7), self.cx())["buggy_fail"], 7)

    def test_foreign_scenario_or_limits_is_rejected(self):
        with self.assertRaises(ValueError):
            tl.replay_count(make_replay(jitter=999), self.cx())
        with self.assertRaises(ValueError):
            tl.replay_count(make_replay(sha="0" * 64), self.cx())

    def test_empty_replay_is_rejected(self):
        run = make_replay()
        (run / "results.jsonl").write_text("")
        with self.assertRaises(ValueError):
            tl.replay_count(run, self.cx())


class RenderTests(unittest.TestCase):
    def build(self, **kw):
        run = make_run()
        cx = tl.select_counterexample(run)
        return tl.build_timeline(cx, tl.replay_count(make_replay(jitter=0, **kw), cx))

    def test_data_carries_both_trials_and_the_replay_count(self):
        data = self.build()
        self.assertEqual(data["replay"]["buggy_fail"], 10)
        self.assertGreater(data["buggy"]["stop_ms"], 50)
        self.assertLess(data["fixed"]["stop_ms"], 50)
        self.assertEqual(data["limit_ms"], 50.0)

    def test_html_is_self_contained_and_prints_the_replay_count(self):
        html = tl.render_html(self.build())
        self.assertIn("10 of 10", html)
        for forbidden in ("http://", "https://", "<script src", "<link", "@import"):
            self.assertNotIn(forbidden, html)
        self.assertIn("<svg", html)
        self.assertIn("safe state", html)
        self.assertIn(LIMITS_SHA256[:12], html)

    def test_partial_replay_is_printed_honestly(self):
        self.assertIn("7 of 10", tl.render_html(self.build(fails=7)))

    def test_caption_passes_the_claims_check(self):
        self.assertEqual(claims_lint.lint(tl.caption(self.build())), [])

    def test_png_is_written(self):
        out = Path(tempfile.mkdtemp()) / "t.png"
        tl.render_png(self.build(), out)
        self.assertEqual(out.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertGreater(out.stat().st_size, 5000)


class CliTests(unittest.TestCase):
    def test_counterexample_and_timeline_commands(self):
        run, replay = make_run(), make_replay(jitter=0)
        out = Path(tempfile.mkdtemp())
        cx_file = out / "counterexample.json"
        self.assertEqual(chaoslab_cli.main(["counterexample", "--run", str(run), "--out", str(cx_file)]), 0)
        self.assertEqual(json.loads(cx_file.read_text())["scenario"]["fault"], "kill")
        self.assertEqual(chaoslab_cli.main(["timeline", "--counterexample", str(cx_file), "--replay-run", str(replay),
                                            "--out", str(out)]), 0)
        for name in ("timeline.png", "timeline.html", "timeline.json"):
            self.assertTrue((out / name).is_file(), name)

    def test_missing_matplotlib_skips_only_the_png_and_says_so(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        run, replay = make_run(), make_replay(jitter=0)
        out = Path(tempfile.mkdtemp())
        cx_file = out / "counterexample.json"
        chaoslab_cli.main(["counterexample", "--run", str(run), "--out", str(cx_file)])
        buf = io.StringIO()
        with mock.patch.object(tl, "render_png", side_effect=ModuleNotFoundError("No module named 'matplotlib'", name="matplotlib")), \
                redirect_stdout(buf):
            code = chaoslab_cli.main(["timeline", "--counterexample", str(cx_file), "--replay-run", str(replay), "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertTrue((out / "timeline.html").is_file() and (out / "timeline.json").is_file())
        self.assertFalse((out / "timeline.png").exists())
        self.assertIn("timeline.png not written: matplotlib is not installed", buf.getvalue())

    def test_other_import_errors_are_not_swallowed(self):
        from unittest import mock
        run, replay = make_run(), make_replay(jitter=0)
        out = Path(tempfile.mkdtemp())
        cx_file = out / "counterexample.json"
        chaoslab_cli.main(["counterexample", "--run", str(run), "--out", str(cx_file)])
        with mock.patch.object(tl, "render_png", side_effect=ModuleNotFoundError("No module named 'numpy'", name="numpy")):
            self.assertEqual(chaoslab_cli.main(["timeline", "--counterexample", str(cx_file), "--replay-run", str(replay),
                                                "--out", str(out)]), 3)

    def test_bad_inputs_exit_three(self):
        out = Path(tempfile.mkdtemp())
        self.assertEqual(chaoslab_cli.main(["counterexample", "--run", str(out / "none"), "--out", str(out / "c.json")]), 3)
        self.assertEqual(chaoslab_cli.main(["timeline", "--counterexample", str(out / "none.json"),
                                            "--replay-run", str(out), "--out", str(out)]), 3)


if __name__ == "__main__":
    unittest.main()
