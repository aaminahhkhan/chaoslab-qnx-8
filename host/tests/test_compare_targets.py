"""Q9: compare two completed runs (for example the VM and the real PC) side by side. It never merges them, never says one is better, and refuses runs
that are not comparable (different rules, different limits, missing files, different builds)."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

HOST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOST))

RULES_A = "a" * 64
LIMITS = "8d45ec702e3c93fefe7153cf699c7ddfc54fc55ad206eff2ef6e5fe72603d0ec"


def make_run(folder, rules=RULES_A, limits=LIMITS, rows=None, rate=(1.02, 1.03), cpus=2, period=1000000):
    folder = Path(folder)
    folder.mkdir(parents=True)
    rows = rows if rows is not None else default_rows(rules)
    (folder / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (folder / "predeclared.json").write_text(json.dumps({"rules_sha256": rules, "limits_sha256": limits, "seed": 11, "cases": 3, "builds": ["motor_buggy", "motor_fixed"]}))
    (folder / "completion.json").write_text(json.dumps({"attempts": len(rows), "rules_sha256": rules, "limits_sha256": limits}))
    (folder / "environment.json").write_text(json.dumps({
        "limits_sha256": limits, "guest_cpus": cpus, "accelerator": None, "clock_period_ns": period, "clock_resolution_ns": period,
        "clock_drift": {"host_per_guest_elapsed_rate_bounds": list(rate)}}))
    return folder


def default_rows(rules=RULES_A, fixed_r2=("PASS", "PASS", "FAIL"), latencies=(20.0, 25.0, 30.0)):
    rows = []
    for i, (r2, lat) in enumerate(zip(fixed_r2, latencies)):
        rows.append({"scenario_id": i, "build": "motor_fixed", "rules_sha256": rules, "R1": "PASS", "R2": r2, "actuator_R1": "PASS",
                     "stop_latency_ms": lat, "max_tick_late_ms": 0.5, "error": ""})
        rows.append({"scenario_id": i, "build": "motor_buggy", "rules_sha256": rules, "R1": "FAIL", "R2": "N/A", "actuator_R1": "PASS",
                     "stop_latency_ms": 90.0 + i, "max_tick_late_ms": None, "error": ""})
    return rows


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        import compare_targets
        self.mod = compare_targets

    def tearDown(self):
        self.tmp.cleanup()

    def run_pair(self, **b_args):
        a = make_run(self.root / "a")
        b = make_run(self.root / "b", **b_args)
        return self.mod.compare(a, b, "VM", "HP")

    def test_a_good_pair_reports_both_sides_with_their_own_counts_and_intervals(self):
        text = self.run_pair(rows=default_rows(fixed_r2=("PASS", "PASS", "PASS")))
        self.assertIn("VM", text)
        self.assertIn("HP", text)
        self.assertRegex(text, r"motor_fixed.*R2.*VM.*PASS 2.*FAIL 1")
        self.assertRegex(text, r"motor_fixed.*R2.*HP.*PASS 3.*FAIL 0")
        self.assertRegex(text, r"95% interval")

    def test_the_two_sides_are_never_merged(self):
        text = self.run_pair()
        for word in ("combined", "pooled", "overall", "total of both"):
            self.assertNotIn(word, text.lower())

    def test_no_ranking_words(self):
        text = self.run_pair(rows=default_rows(fixed_r2=("PASS", "PASS", "PASS"), latencies=(1.0, 2.0, 3.0)))
        self.assertEqual(self.mod.ranking_words(text), [])

    def test_the_ranking_word_scanner_catches_a_bad_sentence(self):    # negative control
        self.assertEqual(self.mod.ranking_words("The HP is faster and better than the VM."), ["better", "faster"])

    def test_different_rules_are_refused(self):
        with self.assertRaises(self.mod.NotComparable) as ctx:
            self.run_pair(rules="b" * 64, rows=default_rows("b" * 64))
        self.assertIn("rules", str(ctx.exception))

    def test_different_limits_are_refused(self):
        with self.assertRaises(self.mod.NotComparable) as ctx:
            self.run_pair(limits="c" * 64)
        self.assertIn("limits", str(ctx.exception))

    def test_a_row_with_other_rules_inside_a_run_is_refused(self):
        rows = default_rows()
        rows[1]["rules_sha256"] = "d" * 64
        with self.assertRaises(self.mod.NotComparable):
            self.run_pair(rows=rows)

    def test_a_missing_file_is_refused(self):
        a = make_run(self.root / "a")
        b = make_run(self.root / "b")
        (b / "environment.json").unlink()
        with self.assertRaises(self.mod.NotComparable):
            self.mod.compare(a, b, "VM", "HP")

    def test_different_builds_are_refused(self):
        rows = [r for r in default_rows() if r["build"] == "motor_fixed"]
        with self.assertRaises(self.mod.NotComparable):
            self.run_pair(rows=rows)

    def test_errored_trials_are_counted_not_dropped(self):
        rows = default_rows()
        rows[0]["error"] = "ssh died"
        rows[0]["R1"] = rows[0]["R2"] = "INCONCLUSIVE"
        text = self.run_pair(rows=rows)
        self.assertRegex(text, r"motor_fixed.*HP.*errored trials: 1")

    def test_latency_and_jitter_and_clock_are_reported_for_each_side(self):
        text = self.run_pair(rate=(1.04, 1.05), cpus=4)
        self.assertRegex(text, r"stop_latency_ms.*VM.*n=3.*median")
        self.assertRegex(text, r"stop_latency_ms.*HP.*n=3.*median")
        self.assertIn("1.0400", text)           # the HP's clock rate bound
        self.assertIn("1.0200", text)           # the VM's
        self.assertIn("- VM: processors 2;", text)
        self.assertIn("- HP: processors 4;", text)

    def test_the_command_line_exits_3_on_a_refusal(self):
        a = make_run(self.root / "a")
        b = make_run(self.root / "b", rules="b" * 64, rows=default_rows("b" * 64))
        out = subprocess.run([sys.executable, str(HOST / "compare_targets.py"), str(a), str(b), "--label-a", "VM", "--label-b", "HP"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 3)
        self.assertIn("NOT COMPARABLE", out.stderr)

    def test_the_command_line_prints_the_report_and_exits_0(self):
        a = make_run(self.root / "a")
        b = make_run(self.root / "b")
        out = subprocess.run([sys.executable, str(HOST / "compare_targets.py"), str(a), str(b), "--label-a", "VM", "--label-b", "HP"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("motor_fixed", out.stdout)


if __name__ == "__main__":
    unittest.main()


class NoLimitsFileTests(unittest.TestCase):
    """The H1 rules file has its own limits and records no hash of spec/limits.toml. Both sides without one are comparable; only one side with one is not."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        import compare_targets
        self.mod = compare_targets

    def tearDown(self):
        self.tmp.cleanup()

    def _without_limits(self, folder):
        pre = json.loads((folder / "predeclared.json").read_text())
        pre.pop("limits_sha256")
        (folder / "predeclared.json").write_text(json.dumps(pre))

    def test_both_without_a_limits_hash_are_comparable(self):
        a, b = make_run(self.root / "a"), make_run(self.root / "b")
        self._without_limits(a)
        self._without_limits(b)
        text = self.mod.compare(a, b, "VM", "HP")
        self.assertIn("not recorded by either run", text)

    def test_only_one_side_with_a_limits_hash_is_refused(self):
        a, b = make_run(self.root / "a"), make_run(self.root / "b")
        self._without_limits(a)
        with self.assertRaises(self.mod.NotComparable):
            self.mod.compare(a, b, "VM", "HP")
