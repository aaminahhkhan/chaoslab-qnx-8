"""A2: the ledger is not trusted on its own. Every row is re-derived from the trial's raw logs, and the ledger file
carries a hash recorded at the end of the campaign. A hand-edited row or ledger is an integrity failure (exit 3)."""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import adapters
import evidence_report
import rules as rl
import suite_verdict as sv
import test_probe_adapter as tpa

ROOT = Path(__file__).resolve().parents[2]
RULES = ROOT / "targets" / "h1_heater" / "h1_heater.toml"
BUILDS = ("guard_slow", "guard_fast")


def h1_run(n=30, slow_ms=80.0, fast_ms=20.0, record_hash=True):
    run = Path(tempfile.mkdtemp()) / "supervised_d7_trust"
    run.mkdir()
    shutil.copy(RULES, run / "rules.toml")
    target = rl.load(run / "rules.toml", check_sources=False)
    rows = []
    for build, ms in (("guard_slow", slow_ms), ("guard_fast", fast_ms)):
        for i in range(n):
            work = run / "trials" / build / f"{i:03d}"
            work.mkdir(parents=True)
            raw = tpa.stop_after_ms(ms)
            (work / "terminal.log").write_text(tpa.FAULT)
            (work / "guard.log").write_text(raw)
            fields, verdicts, _ = adapters.evaluate_trial(target, "kill", 0, tpa.FAULT, raw)
            rows.append(dict(scenario_id=i, build=build, fault="kill", load="none", jitter_us=0,
                             rules_sha256=target.sha256, **fields, **verdicts))
    (run / "predeclared.json").write_text(json.dumps(dict(seed=1, builds=list(BUILDS), cases=[["kill", "none", 0]] * n)))
    write_rows(run, rows, record_hash)
    return run, rows


def write_rows(run, rows, record_hash=True):
    text = "".join(json.dumps(r) + "\n" for r in rows)
    (run / "results.jsonl").write_text(text)
    completion = dict(attempts=len(rows), qualified=True, rules_sha256=rows[0]["rules_sha256"], limits_sha256=None)
    if record_hash:
        completion["results_sha256"] = hashlib.sha256(text.encode()).hexdigest()
    (run / "completion.json").write_text(json.dumps(completion))


class RederivationTests(unittest.TestCase):
    def test_untouched_run_is_evaluated_and_says_what_was_checked(self):
        run, _ = h1_run()
        result = sv.evaluate_run(run, BUILDS, 30)
        self.assertEqual(result["verdicts"], {"guard_slow": "FAIL", "guard_fast": "PASS"})
        self.assertEqual(result["ledger"]["rederived_rows"], 60)
        self.assertEqual(result["ledger"]["hash"], "verified")

    def test_a_hand_edited_verdict_is_an_integrity_failure(self):
        run, rows = h1_run()
        rows[3]["stop"] = "PASS"                     # a buggy trial quietly turned into a pass
        write_rows(run, rows)                        # even with a consistent hash
        with self.assertRaises(sv.InfraError) as caught:
            sv.evaluate_run(run, BUILDS, 30)
        self.assertIn("raw logs", str(caught.exception))
        self.assertIn("guard_slow/003", str(caught.exception))

    def test_an_edited_raw_log_no_longer_matches_the_ledger(self):
        run, _ = h1_run()
        (run / "trials" / "guard_fast" / "007" / "guard.log").write_text(tpa.stop_after_ms(95.0))
        with self.assertRaises(sv.InfraError) as caught:
            sv.evaluate_run(run, BUILDS, 30)
        self.assertIn("guard_fast/007", str(caught.exception))

    def test_a_trial_without_raw_logs_cannot_be_trusted(self):
        run, _ = h1_run()
        shutil.rmtree(run / "trials" / "guard_fast" / "011")
        with self.assertRaises(sv.InfraError) as caught:
            sv.evaluate_run(run, BUILDS, 30)
        self.assertIn("guard_fast/011", str(caught.exception))

    def test_error_rows_are_not_rederived_and_stay_inconclusive(self):
        run, rows = h1_run()
        rows[5].update(error="ssh dropped", stop="INCONCLUSIVE", no_false_trip="INCONCLUSIVE")
        write_rows(run, rows)
        shutil.rmtree(run / "trials" / "guard_slow" / "005")
        result = sv.evaluate_run(run, BUILDS, 30)
        self.assertEqual(result["ledger"]["rederived_rows"], 59)
        self.assertEqual(result["ledger"]["skipped_error_rows"], 1)


class LedgerHashTests(unittest.TestCase):
    def test_a_changed_ledger_fails_the_recorded_hash(self):
        run, rows = h1_run()
        rows[0]["jitter_us"] = 123                   # not a verdict field, so re-derivation alone cannot see it
        (run / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        with self.assertRaises(sv.InfraError) as caught:
            sv.evaluate_run(run, BUILDS, 30)
        self.assertIn("SHA-256", str(caught.exception))

    def test_a_run_without_a_recorded_hash_is_refused(self):
        run, _ = h1_run(record_hash=False)
        with self.assertRaises(sv.InfraError) as caught:
            sv.evaluate_run(run, BUILDS, 30)
        self.assertIn("SHA-256", str(caught.exception))

    def test_a_run_without_completion_record_is_refused(self):
        run, _ = h1_run()
        (run / "completion.json").unlink()
        with self.assertRaises(sv.InfraError) as caught:
            sv.evaluate_run(run, BUILDS, 30)
        self.assertIn("completion.json", str(caught.exception))

    def test_the_report_states_both_checks(self):
        run, _ = h1_run()
        text = evidence_report.build_report(run, 30, BUILDS)["markdown"]
        self.assertIn("re-derived from raw logs: 60 rows", text)
        self.assertIn("results.jsonl SHA-256: verified", text)

    def test_campaign_records_the_hash_at_completion(self):
        import inspect
        import supervised_campaign
        self.assertIn("results_sha256", inspect.getsource(supervised_campaign.main))


if __name__ == "__main__":
    unittest.main()
