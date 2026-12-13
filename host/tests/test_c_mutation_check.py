"""Q3: the C mutation check. Host tests cover the script's own logic with a stub runner; the real run is on the QNX guest."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import c_mutation_check as cmc  # noqa: E402


class MutantSetTests(unittest.TestCase):
    def test_at_least_eight_mutants_with_unique_ids(self):
        ids = [m.id for m in cmc.MUTANTS]
        self.assertGreaterEqual(len(ids), 8)
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_mutant_applies_exactly_once_to_the_current_source(self):
        for m in cmc.MUTANTS:
            with self.subTest(m.id):
                text = (ROOT / m.file).read_text()
                self.assertEqual(text.count(m.old), 1, f"{m.id}: pattern must occur exactly once in {m.file}")
                self.assertNotEqual(m.old, m.new)

    def test_the_required_components_are_covered(self):
        files = {m.file for m in cmc.MUTANTS}
        for needed in ("target/trial_deadline.h", "target/chaoslab_rm.c", "target/flight_recorder.h", "target/chaoslab_cmd.h"):
            self.assertIn(needed, files)

    def test_every_equivalent_claim_has_a_written_reason(self):
        for m in cmc.MUTANTS:
            if m.equivalent_reason is not None:
                self.assertGreater(len(m.equivalent_reason), 40, m.id)


class ApplyTests(unittest.TestCase):
    def test_apply_replaces_one_occurrence(self):
        self.assertEqual(cmc.apply("a b c", "b", "X"), "a X c")

    def test_apply_refuses_zero_or_many_occurrences(self):
        for text in ("a c", "b b"):
            with self.assertRaises(ValueError):
                cmc.apply(text, "b", "X")


class ClassifyTests(unittest.TestCase):
    def test_outcomes(self):
        self.assertEqual(cmc.classify(cmc.Outcome("built", tests_passed=False)), "KILLED")
        self.assertEqual(cmc.classify(cmc.Outcome("built", tests_passed=True)), "SURVIVED")
        self.assertEqual(cmc.classify(cmc.Outcome("build_failed")), "INVALID")
        self.assertEqual(cmc.classify(cmc.Outcome("infrastructure")), "INFRASTRUCTURE")

    def test_a_build_failure_is_never_counted_as_killed(self):
        self.assertNotEqual(cmc.classify(cmc.Outcome("build_failed")), "KILLED")


class RunTests(unittest.TestCase):
    def mutants(self):
        return [cmc.Mutant("X1", "target/chaoslab_cmd.h", "a", "b", "unit"), cmc.Mutant("X2", "target/chaoslab_cmd.h", "c", "d", "unit")]

    def run_with(self, baseline_ok, outcomes):
        calls = []

        def runner(mutant, workdir):
            calls.append(mutant.id)
            return outcomes[mutant.id] if mutant.id != "baseline" else cmc.Outcome("built", tests_passed=baseline_ok)

        return cmc.run(self.mutants(), runner, apply_patch=lambda m, d: None), calls

    def test_a_failing_baseline_stops_everything_and_is_infrastructure(self):
        report, calls = self.run_with(False, {})
        self.assertEqual(report["exit_code"], 3)
        self.assertEqual(calls, ["baseline"])

    def test_survivor_makes_exit_1_and_is_listed(self):
        report, _ = self.run_with(True, {"X1": cmc.Outcome("built", tests_passed=False), "X2": cmc.Outcome("built", tests_passed=True)})
        self.assertEqual(report["exit_code"], 1)
        self.assertEqual([r["id"] for r in report["results"] if r["verdict"] == "SURVIVED"], ["X2"])

    def test_all_killed_is_exit_0_and_counts_are_exact(self):
        report, _ = self.run_with(True, {"X1": cmc.Outcome("built", tests_passed=False), "X2": cmc.Outcome("built", tests_passed=False)})
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual((report["killed"], report["total"]), (2, 2))

    def test_invalid_or_infrastructure_mutants_never_give_exit_0(self):
        for bad in ("build_failed", "infrastructure"):
            report, _ = self.run_with(True, {"X1": cmc.Outcome("built", tests_passed=False), "X2": cmc.Outcome(bad)})
            self.assertNotEqual(report["exit_code"], 0, bad)
            self.assertEqual(report["killed"], 1)

    def test_declared_equivalent_is_reported_not_counted_as_killed(self):
        mutants = [cmc.Mutant("E1", "target/chaoslab_cmd.h", "a", "b", "unit", equivalent_reason="x" * 50)]
        report = cmc.run(mutants, lambda m, d: cmc.Outcome("built", tests_passed=True) if m.id == "baseline" or True else None,
                         apply_patch=lambda m, d: None)
        self.assertEqual(report["results"][0]["verdict"], "EQUIVALENT")
        self.assertEqual(report["killed"], 0)
        self.assertEqual(report["exit_code"], 0)


class PatchTests(unittest.TestCase):
    def test_mutation_is_applied_to_a_copy_never_to_the_repository(self):
        m = cmc.MUTANTS[0]
        before = (ROOT / m.file).read_bytes()
        work = Path(tempfile.mkdtemp())
        cmc.prepare_tree(work)
        cmc.apply_to_tree(m, work)
        self.assertNotEqual((work / m.file).read_bytes(), before)
        self.assertEqual((ROOT / m.file).read_bytes(), before)


class SupervisorMutantTests(unittest.TestCase):
    """The supervisor and its timing helper have mutants, run through the phase B independent-service test on the guest."""
    def test_supervisor_files_are_covered_by_the_supervisor_runner(self):
        mine = [m for m in cmc.MUTANTS if m.runner == "supervisor"]
        self.assertGreaterEqual(len(mine), 4)
        self.assertTrue({"target/safety_supervisor.c", "target/supervision.h"} <= {m.file for m in mine})

    def test_the_guest_script_builds_from_the_folder_it_is_given_and_reports_its_outcome_in_words(self):
        text = (ROOT / "scripts" / "test_phase_b_independent.sh").read_text()
        self.assertIn("CHAOSLAB_TARGET_DIR", text)
        self.assertNotIn("-Itarget", text)
        self.assertNotIn(" target/safety_supervisor.c", text)
        self.assertIn("BUILD_FAILED", text)
        self.assertIn("INDEPENDENT_VERDICT", text)

    def _run(self, returncode, stdout):
        done = subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")
        with mock.patch.object(cmc.subprocess, "run", return_value=done):
            return cmc.guest_runner(cmc.Mutant("S", "target/safety_supervisor.c", "", "", "supervisor"), tempfile.mkdtemp())

    def test_runner_reads_the_script_words_exactly(self):
        self.assertEqual(self._run(0, "INDEPENDENT_VERDICT PASS\n").tests_passed, True)
        self.assertEqual(self._run(1, "INDEPENDENT_VERDICT FAIL\n").tests_passed, False)
        self.assertEqual(self._run(2, "INDEPENDENT_VERDICT FAIL\n").tests_passed, False)    # the audit tool's own failing status
        self.assertEqual(self._run(0, "INDEPENDENT_VERDICT FAIL\n").kind, "infrastructure")   # marker and status must agree
        self.assertEqual(self._run(3, "BUILD_FAILED safety_supervisor\n").kind, "build_failed")
        self.assertEqual(self._run(1, "no marker, ssh died\n").kind, "infrastructure")
        self.assertEqual(self._run(0, "INDEPENDENT_VERDICT FAIL INDEPENDENT_VERDICT PASS").kind, "infrastructure")


if __name__ == "__main__":
    unittest.main()
