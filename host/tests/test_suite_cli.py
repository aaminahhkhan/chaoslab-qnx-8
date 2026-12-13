"""S1: one command, four exit codes, fail-closed evaluation of the raw ledger."""
import json
import tempfile
import unittest
from pathlib import Path

import chaoslab_cli
import suite_verdict as sv
from limits import LIMITS_SHA256
from matrix import scenarios


IDS = ("R1", "R2", "actuator_R1")


def row(i, build, r1="PASS", r2="N/A", act="PASS", error=""):
    return dict(scenario_id=i, build=build, fault="kill", load="none", jitter_us=0,
                limits_sha256=LIMITS_SHA256, R1=r1, R2=r2, actuator_R1=act, error=error)


def good(n, **buggy_fixed):
    rows = []
    for build, r1 in (("motor_buggy", "FAIL"), ("motor_fixed", "PASS")):
        rows += [row(i, build, r1=r1) for i in range(n)]
    return rows


def write_run(rows, builds=("motor_buggy", "motor_fixed"), n=3, raw=None):
    tmp = tempfile.mkdtemp()
    run = Path(tmp) / "supervised_d7_x"
    run.mkdir()
    (run / "predeclared.json").write_text(json.dumps(dict(seed=7, cases=n, builds=list(builds),
                                                         limits_sha256=LIMITS_SHA256)))
    (run / "results.jsonl").write_text(raw if raw is not None else "".join(json.dumps(r) + "\n" for r in rows))
    return run


class RowAndBuildTests(unittest.TestCase):
    def test_row_verdicts_are_fail_closed(self):
        self.assertEqual(sv.row_verdict(row(0, "b"), IDS), "PASS")
        self.assertEqual(sv.row_verdict(row(0, "b", r1="FAIL"), IDS), "FAIL")
        self.assertEqual(sv.row_verdict(row(0, "b", r2="FAIL"), IDS), "FAIL")
        self.assertEqual(sv.row_verdict(row(0, "b", act="FAIL"), IDS), "FAIL")
        self.assertEqual(sv.row_verdict(row(0, "b", r1="INCONCLUSIVE"), IDS), "INCONCLUSIVE")
        self.assertEqual(sv.row_verdict(row(0, "b", error="ssh dropped"), IDS), "INCONCLUSIVE")
        self.assertEqual(sv.row_verdict(row(0, "b", r1="MAYBE"), IDS), "INCONCLUSIVE")
        broken = row(0, "b")
        del broken["actuator_R1"]
        self.assertEqual(sv.row_verdict(broken, IDS), "INCONCLUSIVE")

    def test_build_verdict_fail_beats_inconclusive_beats_pass(self):
        p, i, f = row(0, "b"), row(1, "b", r1="INCONCLUSIVE"), row(2, "b", r1="FAIL")
        self.assertEqual(sv.build_verdict([p, p], IDS), "PASS")
        self.assertEqual(sv.build_verdict([p, i], IDS), "INCONCLUSIVE")
        self.assertEqual(sv.build_verdict([p, i, f], IDS), "FAIL")
        self.assertEqual(sv.build_verdict([], IDS), "INCONCLUSIVE")

    def test_row_with_no_applicable_rule_is_inconclusive_not_pass(self):
        all_na = row(0, "b", r1="N/A", r2="N/A", act="N/A")
        self.assertEqual(sv.row_verdict(all_na, IDS), "INCONCLUSIVE")
        self.assertEqual(sv.row_verdict(dict(all_na, R1="FAIL"), IDS), "FAIL")
        self.assertEqual(sv.build_verdict([all_na] * 40, IDS), "INCONCLUSIVE")

    def test_build_below_minimum_trials_is_inconclusive_but_fail_stands(self):
        p, f = row(0, "b"), row(1, "b", r1="FAIL")
        self.assertEqual(sv.build_verdict([p] * 9, IDS, min_trials=10), "INCONCLUSIVE")
        self.assertEqual(sv.build_verdict([p] * 10, IDS, min_trials=10), "PASS")
        self.assertEqual(sv.build_verdict([p] * 3 + [f], IDS, min_trials=10), "FAIL")

    def test_run_evaluation_applies_the_declared_minimum(self):
        both = ("motor_buggy", "motor_fixed")
        result = sv.evaluate_run(write_run(good(3), n=3), both, 3)
        self.assertEqual(result["verdicts"], {"motor_buggy": "FAIL", "motor_fixed": "INCONCLUSIVE"})
        self.assertEqual(result["exit_code"], 1)

    def test_exit_codes_for_all_four_values(self):
        self.assertEqual(sv.exit_code({"a": "PASS", "b": "PASS"}), 0)
        self.assertEqual(sv.exit_code({"a": "FAIL", "b": "PASS"}), 1)
        self.assertEqual(sv.exit_code({"a": "INCONCLUSIVE", "b": "PASS"}), 2)
        self.assertEqual(sv.exit_code({"a": "FAIL", "b": "INCONCLUSIVE"}), 1)
        self.assertEqual(sv.exit_code({"a": "PASS"}, infra=True), 3)
        self.assertEqual(sv.exit_code({"a": "FAIL"}, infra=True), 3)


class RunEvaluationTests(unittest.TestCase):
    both = ("motor_buggy", "motor_fixed")

    def test_complete_ledger_is_evaluated_per_build(self):
        result = sv.evaluate_run(write_run(good(30), n=30), self.both, 30)
        self.assertEqual(result["verdicts"], {"motor_buggy": "FAIL", "motor_fixed": "PASS"})
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual(result["counts"]["motor_fixed"], {"PASS": 30, "FAIL": 0, "INCONCLUSIVE": 0})
        self.assertEqual(result["limits_sha256"], LIMITS_SHA256)

    def test_fixed_only_run_can_pass(self):
        rows = [r for r in good(30) if r["build"] == "motor_fixed"]
        result = sv.evaluate_run(write_run(rows, builds=("motor_fixed",), n=30), ("motor_fixed",), 30)
        self.assertEqual((result["verdicts"], result["exit_code"]), ({"motor_fixed": "PASS"}, 0))

    def test_inconclusive_row_gives_exit_two_and_stays_visible(self):
        rows = [r for r in good(3) if r["build"] == "motor_fixed"]
        rows[1] = row(1, "motor_fixed", r1="INCONCLUSIVE", error="overlap")
        result = sv.evaluate_run(write_run(rows, builds=("motor_fixed",)), ("motor_fixed",), 3)
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["counts"]["motor_fixed"]["INCONCLUSIVE"], 1)

    def test_infrastructure_problems_raise(self):
        short = good(3)[:-1]
        with self.assertRaises(sv.InfraError):
            sv.evaluate_run(write_run(short), self.both, 3)                 # a missing trial
        dup = good(3) + [row(0, "motor_fixed")]
        with self.assertRaises(sv.InfraError):
            sv.evaluate_run(write_run(dup), self.both, 3)                   # duplicate
        with self.assertRaises(sv.InfraError):
            sv.evaluate_run(write_run([], raw="{not json\n"), self.both, 3)  # malformed
        with self.assertRaises(sv.InfraError):
            sv.evaluate_run(write_run([], raw=""), self.both, 3)             # empty
        wrong = [dict(r, limits_sha256="0" * 64) for r in good(3)]
        with self.assertRaises(sv.InfraError):
            sv.evaluate_run(write_run(wrong), self.both, 3)                 # not the frozen limits
        with self.assertRaises(sv.InfraError):
            sv.evaluate_run(Path(tempfile.mkdtemp()) / "missing", self.both, 3)


class HeadlineTests(unittest.TestCase):
    both = ("motor_buggy", "motor_fixed")

    def d7_like(self, buggy_fail=True):
        rows = [row(i, "motor_buggy", r1="FAIL" if buggy_fail else "PASS", r2="N/A") for i in range(20)]
        rows += [row(i, "motor_fixed", r1="PASS", r2="PASS") for i in range(20)]
        rows[20 + 4] = row(4, "motor_fixed", r1="INCONCLUSIVE", r2="PASS", error="overlap")
        rows[20 + 9] = row(9, "motor_fixed", r1="PASS", r2="FAIL")
        return sv.evaluate_run(write_run(rows, n=20), self.both, 20)

    def test_the_planted_bug_failure_is_labelled_expected_and_exit_code_is_unchanged(self):
        result = self.d7_like()
        self.assertEqual(result["roles"], {"motor_buggy": "planted-bug", "motor_fixed": "candidate"})
        self.assertEqual(result["expectation"]["motor_buggy"], "expected: bug detected")
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual(result["verdicts"]["motor_buggy"], "FAIL")

    def test_headline_names_detection_and_the_fixed_builds_own_numbers(self):
        head = self.d7_like()["headline"]
        self.assertIn("planted bug detected", head)
        self.assertIn("R1 PASS 19/19", head)
        self.assertIn("1 INCONCLUSIVE", head)
        self.assertIn("R2 FAIL 1/20", head)
        self.assertNotEqual(head.strip(), "FAIL")

    def test_an_undetected_planted_bug_is_called_out(self):
        result = self.d7_like(buggy_fail=False)
        self.assertIn("planted bug NOT detected", result["headline"])
        self.assertEqual(result["expectation"]["motor_buggy"], "UNEXPECTED: bug not detected")

    def test_fixed_only_run_has_no_planted_bug_text(self):
        rows = [r for r in good(3) if r["build"] == "motor_fixed"]
        result = sv.evaluate_run(write_run(rows, builds=("motor_fixed",)), ("motor_fixed",), 3)
        self.assertNotIn("planted", result["headline"])
        self.assertIn("R1 PASS 3/3", result["headline"])


class OutputDirectoryTests(unittest.TestCase):
    """A7: a run never goes into a directory that already holds anything (an abandoned or duplicate launch)."""

    def test_non_empty_out_is_refused_before_any_run_and_left_untouched(self):
        from unittest import mock
        out = Path(tempfile.mkdtemp()) / "out"
        (out / "supervised_d7_old").mkdir(parents=True)
        (out / "supervised_d7_old" / "results.jsonl").write_text('{"scenario_id": 0}\n')
        before = sorted(str(p.relative_to(out)) for p in out.rglob("*"))
        with mock.patch.object(chaoslab_cli.subprocess, "Popen", side_effect=AssertionError("a run was started")):
            code = chaoslab_cli.main(["run", "--suite", "safety", "--seed", "1", "--cases", "3", "--out", str(out)])
        self.assertEqual(code, 3)
        self.assertEqual(sorted(str(p.relative_to(out)) for p in out.rglob("*")), before)   # no verdict file added
        self.assertEqual((out / "supervised_d7_old" / "results.jsonl").read_text(), '{"scenario_id": 0}\n')

    def test_the_refusal_names_the_reason(self):
        import contextlib
        import io
        out = Path(tempfile.mkdtemp())
        (out / "x").write_text("keep")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            chaoslab_cli.main(["run", "--suite", "safety", "--seed", "1", "--cases", "3", "--out", str(out)])
        self.assertIn("not empty", buffer.getvalue())


class DefaultCasesTests(unittest.TestCase):
    """The default trial count is the rules file's min_trials, so a default run can reach PASS."""

    def command_for(self, *extra, target=None):
        from unittest import mock
        out = Path(tempfile.mkdtemp()) / "out"
        seen = {}

        def fake_popen(command, **kw):
            seen["command"] = command
            raise OSError("stop here: no guest in unit tests")
        with mock.patch.object(chaoslab_cli.subprocess, "Popen", side_effect=fake_popen):
            args = ["run", "--suite", "safety", "--seed", "1", "--out", str(out), *extra]
            if target:
                args += ["--target", str(target)]
            chaoslab_cli.main(args)
        command = seen["command"]
        return command[command.index("--cases") + 1]

    def test_default_is_the_declared_minimum(self):
        self.assertEqual(self.command_for(), "30")

    def test_another_rules_file_gives_its_own_minimum(self):
        import test_rules_loader as trl
        path = trl.mutate("min_trials = 30", "min_trials = 45")
        self.assertEqual(self.command_for(target=path), "45")

    def test_an_explicit_value_is_kept(self):
        self.assertEqual(self.command_for("--cases", "7"), "7")


class CampaignDiedTests(unittest.TestCase):
    """When the guest campaign process dies before writing a ledger, the error says so and gives its exit code."""

    def run_with_exit_code(self, code):
        import contextlib
        import io
        from unittest import mock
        out = Path(tempfile.mkdtemp()) / "out"

        class Dead:
            returncode = code

            def poll(self):
                return code

            def wait(self):
                return code
        buffer = io.StringIO()
        with mock.patch.object(chaoslab_cli.subprocess, "Popen", return_value=Dead()), contextlib.redirect_stdout(buffer):
            result = chaoslab_cli.main(["run", "--suite", "safety", "--seed", "1", "--cases", "3", "--out", str(out)])
        return result, buffer.getvalue()

    def test_a_campaign_that_died_is_named_with_its_exit_code(self):
        result, text = self.run_with_exit_code(2)
        self.assertEqual(result, 3)
        self.assertIn("campaign process exited with code 2", text)
        self.assertIn("before writing a ledger", text)
        self.assertNotIn("Unreadable ledger", text)


ROOT_DIR = Path(__file__).resolve().parents[2]


class UnfinishedCampaignTests(unittest.TestCase):
    """A campaign that dies before it finishes is named as such, not reported as a missing ledger file."""

    def run_main(self, populate=None, returncode=1):
        import contextlib
        import io
        from unittest import mock
        out = Path(tempfile.mkdtemp()) / "out"

        class FakeProc:
            def __init__(self, *a, **k):
                if populate:
                    populate(out)
                self.returncode = returncode

            def poll(self):
                return self.returncode

            def wait(self):
                return self.returncode
        buffer = io.StringIO()
        with mock.patch.object(chaoslab_cli.subprocess, "Popen", FakeProc), contextlib.redirect_stdout(buffer):
            code = chaoslab_cli.main(["run", "--suite", "safety", "--target", str(ROOT_DIR / "targets/h1_heater/h1_heater.toml"),
                                      "--seed", "1", "--out", str(out)])
        return code, buffer.getvalue(), out


    def test_partial_run_without_completion_record(self):
        def partial(out):
            run = out / "supervised_d7_x"
            run.mkdir(parents=True)
            (run / "predeclared.json").write_text("{}")
            (run / "results.jsonl").write_text('{"scenario_id": 0}\n')
        code, text, _ = self.run_main(partial, returncode=1)
        self.assertEqual(code, 3)
        self.assertIn("campaign process exited with code 1 before it finished", text)
        self.assertNotIn("Unreadable ledger", text)

    def test_a_finished_campaign_with_a_failing_build_is_not_called_unfinished(self):
        import shutil
        import test_ledger_trust as tlt

        def finished(out):
            out.mkdir(parents=True, exist_ok=True)
            run, _ = tlt.h1_run()
            shutil.copytree(run, out / "supervised_d7_x")
        code, text, _ = self.run_main(finished, returncode=1)
        self.assertEqual(code, 1)
        self.assertNotIn("before it finished", text)
        self.assertNotIn("before writing a ledger", text)


class RunFolderArgumentTests(unittest.TestCase):
    """live, report and counterexample take the --out folder of a run or the run folder inside it."""

    def out_folder(self):
        import shutil
        import test_ledger_trust as tlt
        run, _ = tlt.h1_run()
        out = Path(tempfile.mkdtemp())
        shutil.copytree(run, out / "supervised_d7_x")
        return out, out / "supervised_d7_x"

    def test_report_accepts_both_folders(self):
        out, run = self.out_folder()
        for given in (out, run):
            dest = Path(tempfile.mkdtemp()) / "r"
            self.assertEqual(chaoslab_cli.main(["report", "--run", str(given), "--cases", "30", "--out", str(dest)]), 0)
            self.assertTrue((dest / "report.md").is_file())

    def test_live_accepts_both_folders(self):
        out, run = self.out_folder()
        for given in (out, run):
            self.assertEqual(chaoslab_cli.main(["live", "--run", str(given), "--once"]), 0)

    def test_counterexample_accepts_the_out_folder(self):
        out, _ = self.out_folder()
        dest = Path(tempfile.mkdtemp()) / "cx.json"
        self.assertEqual(chaoslab_cli.main(["counterexample", "--run", str(out), "--out", str(dest)]), 0)
        self.assertTrue(dest.is_file())

    def test_an_ambiguous_or_empty_folder_is_refused_with_the_reason(self):
        import contextlib
        import io
        out, run = self.out_folder()
        import shutil
        shutil.copytree(run, out / "supervised_d7_second")
        for given in (out, Path(tempfile.mkdtemp())):
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = chaoslab_cli.main(["live", "--run", str(given), "--once"])
            self.assertEqual(code, 3)
            self.assertIn("campaign run", buffer.getvalue())


class CommandTests(unittest.TestCase):
    def test_evaluate_only_writes_a_verdict_file_and_returns_the_exit_code(self):
        run = write_run(good(3))
        out = Path(tempfile.mkdtemp()) / "out"
        code = chaoslab_cli.main(["run", "--suite", "safety", "--seed", "7", "--out", str(out),
                                  "--evaluate-only", str(run), "--cases", "3"])
        self.assertEqual(code, 1)
        verdict = json.loads((out / "suite-verdict.json").read_text())
        self.assertEqual(verdict["exit_code"], 1)
        self.assertEqual(verdict["seed"], 7)
        self.assertEqual(verdict["suite"], "safety")
        self.assertIs(verdict["seed_changes_scenarios"], False)     # 3 trials sit inside the fixed grid

    def test_unknown_suite_and_bad_arguments_are_infrastructure_errors(self):
        out = Path(tempfile.mkdtemp()) / "o"
        self.assertEqual(chaoslab_cli.main(["run", "--suite", "nope", "--seed", "1", "--out", str(out)]), 3)
        self.assertEqual(chaoslab_cli.main(["run", "--suite", "safety", "--seed", "1", "--out", str(out),
                                            "--evaluate-only", str(out / "none"), "--cases", "3"]), 3)

    def test_exit_three_for_an_incomplete_ledger(self):
        run = write_run(good(3)[:-1])
        out = Path(tempfile.mkdtemp()) / "o"
        self.assertEqual(chaoslab_cli.main(["run", "--suite", "safety", "--seed", "7", "--out", str(out),
                                            "--evaluate-only", str(run), "--cases", "3"]), 3)

    def test_the_same_seed_gives_the_same_scenarios(self):
        self.assertEqual(scenarios(20, 7), scenarios(20, 7))
        self.assertNotEqual(scenarios(60, 7), scenarios(60, 8))
        self.assertEqual(scenarios(20, 7), scenarios(20, 8))     # inside the fixed grid the seed changes nothing


class EntryPointTests(unittest.TestCase):
    def test_repo_root_chaoslab_command_exists_and_is_executable(self):
        import os
        root = Path(__file__).resolve().parents[2]
        self.assertTrue(os.access(root / "chaoslab", os.X_OK))


if __name__ == "__main__":
    unittest.main()
