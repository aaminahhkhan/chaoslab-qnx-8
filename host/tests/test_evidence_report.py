"""S2: claims linter (known-bad inputs first) and a report generated from raw ledgers only."""
import json
import tempfile
import unittest
from pathlib import Path

import claims_lint
import chaoslab_cli
import evidence_report as er
import suite_verdict
from limits import LIMITS_SHA256


class LintTests(unittest.TestCase):
    def bad(self, text):
        self.assertTrue(claims_lint.lint(text), text)

    def good(self, text):
        self.assertEqual(claims_lint.lint(text), [], text)

    def test_overclaiming_words_are_rejected(self):
        for text in ("The fixed build is proven safe.", "Stop is guaranteed within 50 ms.",
                     "It always stops in time.", "Always fine.", "The design is CERTIFIED.",
                     "Worst-case execution time (WCET) is 31 ms."):
            self.bad(text)

    def test_negated_wcet_and_proof_statements_are_allowed(self):
        self.good("A measured maximum is not a WCET bound.")
        self.good("PASS means no violation in the trials run; it is not a proof.")

    def test_rates_without_an_interval_are_rejected(self):
        self.bad("0/200 failures.")
        self.bad("99.5% of trials pass.")
        self.bad("Fixed build: 200 pass, 0 fail, 0.0% failure rate.")

    def test_rates_with_a_bound_are_accepted(self):
        self.good("0/199 failures (95% upper bound 1.49%).")
        self.good("199/199 FAIL (95% lower bound 98.5%).")
        self.good("1 of 148 loaded ticks exceeded the limit (95% interval 0.0 to 3.2%).")

    def test_bare_millisecond_values_need_an_observed_or_bound_label(self):
        self.bad("The stop takes 23.09 ms.")
        self.good("Median stop latency 23.09 ms (observed).")
        self.good("R1 limit 50 ms.")
        self.good("Maximum observed latency 30.96 ms.")

    def test_reports_the_offending_line_number(self):
        found = claims_lint.lint("fine line\nIt always works.\n")
        self.assertEqual(found[0]["line"], 2)


class IntervalTests(unittest.TestCase):
    def test_zero_failure_upper_bound_is_the_rule_of_three_form(self):
        self.assertAlmostEqual(er.cp_upper(0, 10), 1 - 0.05 ** (1 / 10), places=6)
        self.assertAlmostEqual(er.cp_upper(0, 199), 1 - 0.05 ** (1 / 199), places=6)

    def test_clopper_pearson_known_values(self):
        self.assertAlmostEqual(er.cp_upper(1, 10), 0.3942, places=3)
        self.assertEqual(er.cp_upper(10, 10), 1.0)
        self.assertAlmostEqual(er.cp_lower(10, 10), 0.05 ** (1 / 10), places=6)
        self.assertEqual(er.cp_lower(0, 10), 0.0)

    def test_invalid_counts_raise(self):
        for args in ((-1, 5), (6, 5), (0, 0)):
            with self.assertRaises(ValueError):
                er.cp_upper(*args)


def row(i, build, r1, r2="N/A", act="PASS", error="", latency=None):
    return dict(scenario_id=i, build=build, fault="kill", load="none", jitter_us=0,
                limits_sha256=LIMITS_SHA256, R1=r1, R2=r2, actuator_R1=act, error=error,
                stop_latency_ms=latency)


def make_run(rows, n, builds=("motor_buggy", "motor_fixed"), environment=True):
    run = Path(tempfile.mkdtemp()) / "supervised_d7_t"
    run.mkdir()
    (run / "predeclared.json").write_text(json.dumps(dict(seed=7, cases=[], builds=list(builds), attempts_per_case=1,
                                                         limits_sha256=LIMITS_SHA256)))
    (run / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    if environment:
        (run / "environment.json").write_text(json.dumps(dict(accelerator=dict(enabled=True, vcpus=2),
                                                              limits_sha256=LIMITS_SHA256)))
    return run


def sample_rows(n=20):
    rows = [row(i, "motor_buggy", "FAIL", latency=90.0 + i) for i in range(n)]
    rows += [row(i, "motor_fixed", "PASS", latency=10.0 + i) for i in range(n)]
    rows[n + 3] = row(3, "motor_fixed", "INCONCLUSIVE", error="decision overlaps fault onset")
    rows[n + 5] = row(5, "motor_fixed", "PASS", r2="FAIL", latency=15.0)
    return rows


class ReportTests(unittest.TestCase):
    def report(self, rows=None, n=20, **kw):
        return er.build_report(make_run(rows or sample_rows(n), n, **kw), cases=n)

    def test_counts_come_from_the_ledger(self):
        data = self.report()["data"]
        fixed = data["builds"]["motor_fixed"]
        self.assertEqual(fixed["attempts"], 20)
        self.assertEqual(fixed["verdict_counts"], {"PASS": 18, "FAIL": 1, "INCONCLUSIVE": 1})
        self.assertEqual(fixed["primary"], {"PASS": 19, "FAIL": 0, "INCONCLUSIVE": 1})
        self.assertEqual(fixed["other_rules"]["R2"]["counts"]["FAIL"], 1)
        self.assertEqual(data["builds"]["motor_buggy"]["primary"]["FAIL"], 20)
        self.assertEqual(data["excluded"], 0)
        self.assertEqual(data["retried"], 0)

    def test_inconclusive_rows_are_listed_not_dropped(self):
        report = self.report()
        self.assertEqual(report["data"]["builds"]["motor_fixed"]["inconclusive_ids"], [3])
        self.assertIn("decision overlaps fault onset", report["markdown"])

    def test_upper_bound_and_observed_statistics(self):
        fixed = self.report()["data"]["builds"]["motor_fixed"]
        self.assertAlmostEqual(fixed["primary_fail_upper_bound"], er.cp_upper(0, 19), places=9)
        lat = fixed["latency_ms"]
        self.assertEqual((lat["min"], lat["max"]), (10.0, 29.0))
        self.assertEqual(lat["p99"], "insufficient samples (need 500)")
        self.assertEqual(lat["p99.9"], "insufficient samples (need 5000)")

    def test_markdown_carries_provenance_and_the_qemu_limit_line(self):
        md = self.report()["markdown"]
        self.assertIn(LIMITS_SHA256, md)
        self.assertIn("QEMU/KVM", md)
        self.assertIn("not absolute timing on real hardware", md)
        self.assertIn("two-vCPU", md)

    def test_generated_report_passes_its_own_claims_check(self):
        self.assertEqual(claims_lint.lint(self.report()["markdown"]), [])

    def test_report_for_the_buggy_build_uses_a_detection_lower_bound(self):
        buggy = self.report()["data"]["builds"]["motor_buggy"]
        self.assertAlmostEqual(buggy["primary_detection_lower_bound"], er.cp_lower(20, 20), places=9)

    def test_missing_ledger_or_wrong_limits_is_an_infrastructure_error(self):
        run = make_run(sample_rows(), 20)
        (run / "results.jsonl").unlink()
        with self.assertRaises(suite_verdict.InfraError):
            er.build_report(run, cases=20)
        bad = [dict(r, limits_sha256="0" * 64) for r in sample_rows()]
        with self.assertRaises(suite_verdict.InfraError):
            er.build_report(make_run(bad, 20), cases=20)

    def test_missing_environment_fingerprint_is_stated_not_invented(self):
        rows = [row(i, "motor_fixed", "PASS", latency=10.0 + i) for i in range(20)]
        run = make_run(rows, 20, builds=("motor_fixed",), environment=False)
        report = er.build_report(run, cases=20)
        self.assertIn("fingerprint: MISSING", report["markdown"])
        self.assertEqual(report["data"]["verdict"], "INCONCLUSIVE")      # a clean ledger is not enough without it
        self.assertEqual(report["data"]["exit_code"], 2)

    def test_markdown_leads_with_the_headline_and_labels_the_expected_failure(self):
        md = self.report()["markdown"]
        self.assertTrue(md.splitlines()[2].startswith("Headline: "))
        self.assertIn("planted bug detected", md.splitlines()[2])
        self.assertIn("FAIL (expected: bug detected)", md)
        self.assertIn("includes the expected FAIL of the planted-bug build", md)
        self.assertEqual(claims_lint.lint(md), [])

    def test_overall_verdict_matches_the_s1_evaluation(self):
        run = make_run(sample_rows(), 20)
        s1 = suite_verdict.evaluate_run(run, ("motor_buggy", "motor_fixed"), 20)
        self.assertEqual(er.build_report(run, cases=20)["data"]["exit_code"], s1["exit_code"])


class CliTests(unittest.TestCase):
    def test_report_command_writes_markdown_and_json(self):
        run = make_run(sample_rows(), 20)
        out = Path(tempfile.mkdtemp())
        code = chaoslab_cli.main(["report", "--run", str(run), "--cases", "20", "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertTrue((out / "report.md").read_text().startswith("# ChaosLab evidence report"))
        self.assertEqual(json.loads((out / "report.json").read_text())["builds"]["motor_fixed"]["attempts"], 20)

    def test_report_command_returns_three_on_a_bad_run(self):
        out = Path(tempfile.mkdtemp())
        self.assertEqual(chaoslab_cli.main(["report", "--run", str(out / "none"), "--cases", "20",
                                            "--out", str(out)]), 3)


if __name__ == "__main__":
    unittest.main()
