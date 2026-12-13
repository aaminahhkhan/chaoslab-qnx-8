"""Q5: same seed, same scenario list, same verdicts. scripts/determinism_check.py compares two finished run folders from files only
(host side; the real runs are on the guest). Exit 0 = same, 1 = a difference (a finding), 2 = INCONCLUSIVE (files missing or
incomplete), 3 = not a same-seed, same-rules comparison."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOST = Path(__file__).resolve().parents[1]
ROOT = HOST.parent
sys.path.insert(0, str(HOST))
sys.path.insert(0, str(ROOT / "scripts"))

import rules  # noqa: E402

RULES = ROOT / "targets" / "navmotor.toml"
BUILDS = ["motor_buggy", "motor_fixed"]


def make_run(folder, seed=11, count=100, verdicts=None, mutate_cases=None, rules_sha=None):
    """A run folder shaped like the real one: OUT/suite-verdict.json and OUT/supervised_x/{predeclared.json,results.jsonl,rules.toml}."""
    target = rules.load(RULES)
    cases = [list(c) for c in target.scenarios(count, seed)]
    if mutate_cases:
        mutate_cases(cases)
    inner = Path(folder) / "supervised_x"
    inner.mkdir(parents=True)
    shutil.copy(RULES, inner / "rules.toml")
    (inner / "predeclared.json").write_text(json.dumps(dict(
        builds=BUILDS, seed=seed, cases=cases, target=target.name, rules_sha256=rules_sha or target.sha256)))
    with open(inner / "results.jsonl", "w") as f:
        for build in BUILDS:
            for i, (fault, load, jitter) in enumerate(cases):
                f.write(json.dumps(dict(build=build, scenario_id=i, fault=fault, load=load, jitter_us=jitter, error="")) + "\n")
    (Path(folder) / "suite-verdict.json").write_text(json.dumps(dict(
        seed=seed, cases=count, exit_code=1, rules_sha256=rules_sha or target.sha256, builds=BUILDS,
        verdicts=verdicts or {"motor_buggy": "FAIL", "motor_fixed": "PASS"})))
    return Path(folder)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        import determinism_check
        self.check = determinism_check.compare

    def pair(self, a=None, b=None):
        a = a or {}
        b = b or {}
        return make_run(self.tmp / "a", **a), make_run(self.tmp / "b", **b)


class DeterminismTests(Base):
    def test_two_identical_runs_agree(self):
        code, facts, problems = self.check(*self.pair())
        self.assertEqual((code, problems), (0, []))
        self.assertEqual(facts["scenarios"], 100)

    def test_a_different_seed_is_not_a_same_seed_comparison(self):
        code, _, problems = self.check(*self.pair(b=dict(seed=12)))
        self.assertEqual(code, 3)
        self.assertTrue(any("seed" in p for p in problems))

    def test_different_seeds_really_do_change_a_long_scenario_list(self):
        target = rules.load(RULES)
        self.assertNotEqual(target.scenarios(100, 11), target.scenarios(100, 12))

    def test_different_rules_hash_is_refused(self):
        code, _, problems = self.check(*self.pair(b=dict(rules_sha="0" * 64)))
        self.assertEqual(code, 3)

    def test_a_reordered_scenario_list_is_a_difference(self):
        def swap(cases):
            cases[10], cases[11] = cases[11], cases[10]
        code, _, problems = self.check(*self.pair(b=dict(mutate_cases=swap)))
        self.assertEqual(code, 1)
        self.assertTrue(any("scenario list" in p for p in problems))

    def test_a_list_the_seed_does_not_produce_is_a_difference_even_if_both_runs_share_it(self):
        def swap(cases):
            cases[10], cases[11] = cases[11], cases[10]
        code, _, problems = self.check(*self.pair(a=dict(mutate_cases=swap), b=dict(mutate_cases=swap)))
        self.assertEqual(code, 1)
        self.assertTrue(any("not what the seed" in p for p in problems))

    def test_a_different_verdict_is_a_difference_and_names_the_build(self):
        code, facts, problems = self.check(*self.pair(b=dict(verdicts={"motor_buggy": "FAIL", "motor_fixed": "FAIL"})))
        self.assertEqual(code, 1)
        self.assertTrue(any("motor_fixed" in p for p in problems))

    def test_ledger_rows_out_of_planned_order_are_a_difference(self):
        a, b = self.pair()
        ledger = next(b.glob("supervised_*/results.jsonl"))
        lines = ledger.read_text().splitlines()
        lines[3], lines[4] = lines[4], lines[3]
        ledger.write_text("\n".join(lines) + "\n")
        code, _, problems = self.check(a, b)
        self.assertEqual(code, 1)
        self.assertTrue(any("ledger" in p for p in problems))

    def test_a_missing_verdict_file_is_inconclusive_never_same(self):
        a, b = self.pair()
        (b / "suite-verdict.json").unlink()
        self.assertEqual(self.check(a, b)[0], 2)

    def test_a_ledger_shorter_than_the_plan_is_inconclusive(self):
        a, b = self.pair()
        ledger = next(b.glob("supervised_*/results.jsonl"))
        ledger.write_text("".join(ledger.read_text().splitlines(True)[:-1]))
        self.assertEqual(self.check(a, b)[0], 2)

    def test_command_line_exit_code_follows_the_result(self):
        a, b = self.pair()
        run = lambda: subprocess.run([sys.executable, str(ROOT / "scripts" / "determinism_check.py"), str(a), str(b)], capture_output=True, text=True)
        same = run()
        self.assertEqual(same.returncode, 0)
        self.assertIn("DETERMINISM_OK", same.stdout)
        (b / "suite-verdict.json").unlink()
        self.assertEqual(run().returncode, 2)


if __name__ == "__main__":
    unittest.main()
