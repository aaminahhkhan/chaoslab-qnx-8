"""Audit 2 (A1): tests that kill mutants which survived the first mutation check. Each test names the mutant."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import adapters
import claims_lint
import evidence_report
import liveview as lv
import recorder_dump as rd
import recorder_overhead as ro
import rules as rl
import suite_verdict as sv
import test_flight_recorder_dump as fr
import test_recorder_overhead as tro
import test_suite_cli as tsc
import timeline as tl
from limits import LIMITS_SHA256

ROOT = Path(__file__).resolve().parents[2]
BUNDLED = ROOT / "targets" / "navmotor.toml"


def recorded_run(rows, rules_sha_override=None):
    """A run directory that holds its own copy of the rules file, as every new run does."""
    run = tsc.write_run(rows, n=30)
    shutil.copy(BUNDLED, run / "rules.toml")
    target = rl.load(run / "rules.toml")
    for r in rows:
        r["rules_sha256"] = rules_sha_override or target.sha256
    (run / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return run, target


class RulesHashCheckTests(unittest.TestCase):  # M07
    both = ("motor_buggy", "motor_fixed")

    def test_matching_hash_is_accepted(self):
        run, _ = recorded_run(tsc.good(30))
        self.assertEqual(sv.evaluate_run(run, self.both, 30)["verdicts"]["motor_fixed"], "PASS")

    def test_rows_from_another_rules_file_are_infrastructure_errors(self):
        run, _ = recorded_run(tsc.good(30), rules_sha_override="0" * 64)
        with self.assertRaises(sv.InfraError):
            sv.evaluate_run(run, self.both, 30)

    def test_one_foreign_row_is_enough(self):
        rows = tsc.good(30)
        run, target = recorded_run(rows)
        rows[7]["rules_sha256"] = "f" * 64
        (run / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        with self.assertRaises(sv.InfraError):
            sv.evaluate_run(run, self.both, 30)


class FrozenSpecKeyTests(unittest.TestCase):  # M09
    def test_rule_without_spec_key_is_rejected_under_frozen_limits(self):
        import test_rules_loader as trl
        path = trl.mutate('limit_ms = 50\nspec_key = "r1_motor_stop_ms"\n', 'limit_ms = 50\n')
        with self.assertRaises(rl.RulesError) as caught:
            rl.load(path)
        self.assertIn("spec_key", str(caught.exception))


class DumpAuditTests(unittest.TestCase):  # M21, M23, M24
    def verdict(self, head, rows, **kw):
        return rd.verify_dump(fr.dump(head, rows), **kw)

    def fault(self, stop, before_ms, after_ms):
        return dict(hz=fr.HZ, before=(stop - before_ms * 1_000_000,) * 2 + (stop - before_ms * 1_000_000 + 1000,),
                    after=(stop - after_ms * 1_000_000,) * 2 + (stop - after_ms * 1_000_000 + 1000,))

    def test_sequence_numbers_must_increase(self):  # M21
        head, rows = fr.healthy()
        rows[100]["seq"] = rows[99]["seq"]
        result = self.verdict(head, rows)
        self.assertEqual(result["verdict"], "FAIL")
        self.assertTrue(any("strictly increasing" in r for r in result["reasons"]))

    def test_latency_over_r1_through_the_fault_clock_is_a_fail(self):  # M23
        head, rows = fr.healthy()
        result = self.verdict(head, rows, fault_clock=self.fault(rows[-1]["mono_ns"], 80, 79))
        self.assertEqual(result["verdict"], "FAIL")
        self.assertIn("fault-to-STOP latency exceeds R1", result["reasons"])
        self.assertEqual(result["latency"]["r1"], "FAIL")

    def test_latency_straddling_r1_is_inconclusive(self):  # M24
        head, rows = fr.healthy()
        result = self.verdict(head, rows, fault_clock=self.fault(rows[-1]["mono_ns"], 52, 48))
        self.assertEqual(result["verdict"], "INCONCLUSIVE")
        self.assertIn("fault-to-STOP latency interval straddles R1", result["reasons"])


class ReplayCountTests(unittest.TestCase):  # M27
    def test_only_passing_candidate_trials_are_counted(self):
        run = tl_make_replay(fixed_fail=3)
        cx = {"scenario": {"fault": "kill", "load": "none", "jitter_us": 100}, "limits_sha256": LIMITS_SHA256,
              "rules_sha256": None, "rule": "R1", "planted_build": "motor_buggy", "candidate_build": "motor_fixed"}
        result = tl.replay_count(run, cx)
        self.assertEqual((result["fixed_pass"], result["fixed_total"]), (7, 10))


def tl_make_replay(fixed_fail):
    import test_timeline as tt
    run = tt.make_replay()
    rows = [json.loads(l) for l in (run / "results.jsonl").read_text().splitlines()]
    seen = 0
    for r in rows:
        if r["build"] == "motor_fixed" and seen < fixed_fail:
            r["R1"] = "FAIL"
            seen += 1
    (run / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return run


class AdapterTests(unittest.TestCase):  # M30, M31
    target = rl.load(BUNDLED)

    def test_before_any_evidence_every_applicable_rule_is_inconclusive(self):  # M30
        self.assertEqual(adapters.initial_verdicts(self.target, "kill", 0),
                         {"R1": "INCONCLUSIVE", "R2": "N/A", "actuator_R1": "INCONCLUSIVE"})
        self.assertEqual(adapters.initial_verdicts(self.target, "kill", 2)["R2"], "INCONCLUSIVE")
        self.assertEqual(set(adapters.initial_verdicts(self.target, "no_such_fault", 2).values()), {"N/A"})

    def clocks(self, stop_ms=20.0):
        ns = round(stop_ms * 1e6)
        clock = {"mono_ns": (ns, ns + 1000), "cycle_ns": (ns, ns + 1000)}
        return {"motor": [clock], "actuator": clock, "actuator_observation_upper_ns": ns + 2000, "actuator_cause": 2}

    def trial(self, r1, error=""):
        result = {"R1": r1, "R2": "N/A", "error": error, "stop_ms": 20.0}
        with mock.patch.object(adapters, "evaluate", return_value=result), \
                mock.patch.object(adapters, "stop_bounds", return_value=self.clocks()):
            return adapters.evaluate_trial(self.target, "kill", 0, "terminal", "raw")[1]

    def test_recorder_that_could_not_decide_overrides_a_passing_clock_interval(self):  # M31
        self.assertEqual(self.trial("PASS")["R1"], "PASS")
        self.assertEqual(self.trial("INCONCLUSIVE")["R1"], "INCONCLUSIVE")
        self.assertEqual(self.trial("PASS", error="x")["R1"], "INCONCLUSIVE")


class ReportSelfCheckTests(unittest.TestCase):  # M34, M17
    def test_report_that_fails_its_own_claims_check_is_refused(self):
        run, _ = recorded_run(tsc.good(30))
        with mock.patch.object(claims_lint, "lint", return_value=[{"line": 1, "rule": "x", "text": "y"}]):
            with self.assertRaises(sv.InfraError) as caught:
                evidence_report.build_report(run, 30, ("motor_buggy", "motor_fixed"))
        self.assertIn("claims check", str(caught.exception))

    def test_wcet_is_flagged_unless_negated(self):  # M17
        self.assertEqual([p["rule"] for p in claims_lint.lint("The WCET of the stop path is measured.")],
                         ["WCET is never claimed from a measured maximum"])
        self.assertEqual(claims_lint.lint("This is not a WCET."), [])


class LiveViewGapTests(unittest.TestCase):  # M42, M44
    def test_a_latency_lands_in_its_own_histogram_bin(self):  # M42
        import test_liveview as tv
        s = lv.snapshot(tv.run_dir([tv.row(0, "motor_fixed", lat=20.0)]), tv.TARGET, cases=4)
        counts = s["builds"]["motor_fixed"]["histogram"]["counts"]
        bin_ms = 50.0 * lv.SPAN / lv.BINS
        self.assertEqual(counts[int(20.0 / bin_ms)], 1)
        self.assertEqual(sum(counts), 1)

    def test_unparseable_lines_are_counted_not_dropped(self):  # M44
        import test_liveview as tv
        d = tv.run_dir([tv.row(0, "motor_fixed")])
        with open(d / "results.jsonl", "a") as handle:
            handle.write("{broken json\n")
        self.assertEqual(lv.snapshot(d, tv.TARGET, cases=4)["drops"]["unreadable_lines"], 1)


class OverheadStraddleTests(unittest.TestCase):  # M51
    def test_interval_straddling_the_margin_is_inconclusive_not_pass(self):
        trials = tro.set_of(20_000_000, variant="off") + tro.set_of(20_000_000, variant="on", extra=1_000_000)
        result = ro.analyze(trials, tro.R1)
        low, high = result["median_diff_ci_ms"]
        self.assertLessEqual(low, 1.0)
        self.assertGreaterEqual(high, 1.0)
        self.assertEqual(result["verdict"], "INCONCLUSIVE", result)
        self.assertTrue(result["inconclusive_overhead"])


if __name__ == "__main__":
    unittest.main()
