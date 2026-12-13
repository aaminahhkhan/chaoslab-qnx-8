"""S6: rules-file loader. Strict parsing, no nav/motor special cases, the bundled example is an ordinary rules file."""
import contextlib
import io
import re
import atexit
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

import chaoslab_cli
import limits
import matrix
import rules as rl

ROOT = Path(__file__).resolve().parents[2]
BUNDLED = ROOT / "targets" / "navmotor.toml"
_SCRATCH = []


def _clean_scratch():
    for d in _SCRATCH:
        shutil.rmtree(d, ignore_errors=True)


def tearDownModule():
    _clean_scratch()


# Other test modules call mutate() after this module's tearDownModule has run; clean up what they leave when the process ends.
atexit.register(_clean_scratch)


def scratch():
    d = Path(tempfile.mkdtemp(dir=ROOT / "targets"))
    _SCRATCH.append(d)
    return d


def mutate(old, new, count=1, base=None):
    """A copy of the bundled rules text with one corruption, written next to the bundled file's sources."""
    text = (base or BUNDLED.read_text())
    assert old in text, old
    path = scratch() / "bad.toml"
    path.write_text(text.replace(old, new, count))
    return path


class BundledFileTests(unittest.TestCase):
    def test_bundled_example_loads_and_limits_equal_the_frozen_spec(self):
        target = rl.load(BUNDLED)
        limits_by_id = {r["id"]: r["limit_ms"] for r in target.rules}
        self.assertEqual(limits_by_id["R1"], limits.R1_MS)
        self.assertEqual(limits_by_id["R2"], limits.R2_MS)
        self.assertEqual(limits_by_id["actuator_R1"], limits.R1_MS)
        self.assertTrue(target.frozen_limits)
        self.assertEqual(target.adapter_level, 1)

    def test_bundled_roles_come_from_the_file(self):
        target = rl.load(BUNDLED)
        self.assertEqual(target.roles, {"motor_buggy": "planted_bug", "motor_fixed": "candidate"})
        self.assertEqual(target.detected_by("motor_buggy"), "R1")

    def test_scenarios_equal_the_original_matrix_grid_for_every_seed(self):
        target = rl.load(BUNDLED)
        for count, seed in ((10, 11), (40, 42), (200, 42), (200, 7), (60, 1)):
            self.assertEqual(target.scenarios(count, seed), matrix.scenarios(count, seed))

    def test_rules_hash_changes_with_one_byte(self):
        a = rl.load(BUNDLED)
        text = BUNDLED.read_text()
        path = scratch() / "copy.toml"
        path.write_text(text + "\n")
        self.assertNotEqual(a.sha256, rl.load(path).sha256)
        self.assertEqual(len(a.sha256), 64)

    def test_limits_that_differ_from_the_frozen_spec_are_rejected_when_frozen(self):
        with self.assertRaisesRegex(rl.RulesError, "limit_ms"):
            rl.load(mutate("limit_ms = 50", "limit_ms = 60"))


class StrictnessTests(unittest.TestCase):
    def assertRejected(self, path, key):
        with self.assertRaises(rl.RulesError) as caught:
            rl.load(path)
        self.assertIn(key, str(caught.exception))

    def test_unknown_key_names_the_key(self):
        self.assertRejected(mutate('name = "navmotor"', 'name = "navmotor"\nspeling = 1'), "speling")

    def test_unknown_key_in_a_rule(self):
        self.assertRejected(mutate('id = "R1"', 'id = "R1"\nlimitt_ms = 5'), "limitt_ms")

    def test_duplicate_toml_key_names_the_key(self):
        self.assertRejected(mutate('name = "navmotor"', 'name = "navmotor"\nname = "x"'), "name")

    def test_duplicate_rule_id(self):
        self.assertRejected(mutate('id = "R2"', 'id = "R1"'), "R1")

    def test_duplicate_fault_load_build_artifact_ids(self):
        self.assertRejected(mutate('id = "freeze"', 'id = "kill"'), "kill")
        self.assertRejected(mutate('id = "p10"', 'id = "none"'), "none")
        self.assertRejected(mutate('name = "motor_fixed"', 'name = "motor_buggy"'), "motor_buggy")
        self.assertRejected(mutate('[[artifact]]\nid = "nav"', '[[artifact]]\nid = "safety_supervisor"'),
                            "safety_supervisor")

    def test_zero_negative_or_missing_limit(self):
        self.assertRejected(mutate("limit_ms = 50", "limit_ms = 0", 1), "limit_ms")
        self.assertRejected(mutate("limit_ms = 50", "limit_ms = -5", 1), "limit_ms")
        self.assertRejected(mutate('kind = "stop_within"\nlimit_ms = 50\n', 'kind = "stop_within"\n'), "limit_ms")

    def test_verdict_on_missing_pass_is_rejected(self):
        self.assertRejected(mutate('verdict_on_missing = "INCONCLUSIVE"', 'verdict_on_missing = "PASS"', 1),
                            "verdict_on_missing")

    def test_fault_type_outside_the_allowed_list(self):
        self.assertRejected(mutate('type = "signal"', 'type = "format_disk"', 1), "type")

    def test_planner_must_be_a_process_the_file_starts(self):
        self.assertRejected(mutate('planner = "nav"', 'planner = "somebody_elses_pid"'), "planner")

    def test_unsafe_load_priority_needs_extreme_mode(self):
        self.assertRejected(mutate("priority = 49\ncopies = 1", "priority = 50\ncopies = 1"), "priority")

    def test_unknown_step_op_and_placeholder(self):
        self.assertRejected(mutate('op = "wait"', 'op = "reboot"', 1), "op")
        self.assertRejected(mutate('"${shm}"', '"${nonsense}"', 1), "nonsense")

    def test_shell_metacharacters_in_a_ready_pattern_are_rejected(self):
        self.assertRejected(mutate('ready = "^INJECTOR_ARMED$"', 'ready = "^X$\\"; reboot; echo \\""'), "ready")

    def test_exec_must_name_a_declared_program(self):
        self.assertRejected(mutate('exec = "nav"', 'exec = "/bin/sh"'), "exec")

    def test_source_outside_the_rules_directory_and_repo_is_rejected(self):
        self.assertRejected(mutate('source = "target/nav.c"', 'source = "/etc/passwd"'), "source")
        self.assertRejected(mutate('source = "target/nav.c"', 'source = "../../../../etc/passwd"'), "source")

    def test_rule_kind_unsupported_by_the_adapter_format(self):
        self.assertRejected(mutate('format = "recorder_csv"', 'format = "line"'), "kind")

    def test_wrong_schema_version(self):
        self.assertRejected(mutate("schema = 1", "schema = 2"), "schema")

    def test_malformed_toml(self):
        path = scratch() / "junk.toml"
        path.write_text("schema = = 1")
        with self.assertRaises(rl.RulesError):
            rl.load(path)


class IndependentTargetShapeTests(unittest.TestCase):
    """A rules file shaped like the H1 target: plain program, no ChaosLab protocol, sources beside the rules file."""
    TEXT = '''
schema = 1
[target]
name = "tiny"
planner = "worker"
tier_profile = "n/a"
frozen_limits = false
stale_files = []
collect = []
report_logs = ["worker.log", "fault.log"]
[adapter]
kind = "probe"
format = "line"
file = "worker.log"
[[artifact]]
id = "worker_ok"
source = "worker.c"
[[build]]
name = "worker_slow"
source = "worker.c"
flags = ["-DREACT_MS=80"]
role = "planted_bug"
detected_by = "stop"
[[build]]
name = "worker_fast"
source = "worker.c"
flags = ["-DREACT_MS=10"]
role = "candidate"
[[step]]
op = "start"
id = "worker"
exec = "${build}"
args = []
log = "worker.log"
ready = "^WORKER_READY$"
[[step]]
op = "fault"
[[step]]
op = "sleep"
seconds = 0.5
[injector]
exec = "chaoslab_inject"
args = ["${signal}", "${planner_pid}", "${jitter_us}"]
args_loaded = ["${signal}", "${planner_pid}", "${jitter_us}", "${deadline_ns}"]
[[fault]]
id = "kill"
type = "signal"
signal = "SIGKILL"
[[load]]
id = "none"
priority = 0
copies = 0
[[rules]]
id = "stop"
kind = "stop_within"
limit_ms = 40
verdict_on_missing = "INCONCLUSIVE"
[campaign]
seed = 3
jitter_grid_us = [1000]
jitter_max_us = 2000
'''

    def write(self, text):
        d = Path(tempfile.mkdtemp())
        (d / "worker.c").write_text("int main(void){return 0;}\n")
        (d / "tiny.toml").write_text(text)
        return d / "tiny.toml"

    def test_loads_without_any_chaoslab_change(self):
        target = rl.load(self.write(self.TEXT))
        self.assertEqual(target.roles, {"worker_slow": "planted_bug", "worker_fast": "candidate"})
        self.assertEqual(target.rule_ids, ["stop"])
        self.assertFalse(target.frozen_limits)

    def test_scenarios_come_from_the_file(self):
        target = rl.load(self.write(self.TEXT))
        grid = target.scenarios(5, 3)
        self.assertEqual(grid[0], ("kill", "none", 0))
        self.assertEqual(len(grid), 5)

    def test_guest_script_is_valid_shell(self):
        import guest_script
        target = rl.load(self.write(self.TEXT))
        script = guest_script.render(target)
        subprocess.run(["sh", "-n"], input=script.encode(), check=True)
        self.assertIn('"$bin/$build"', script)


class BlackboxAdapterTests(unittest.TestCase):
    """Level 0: the rules file only names something observable; ChaosLab's own watcher timestamps the change."""
    BASE = IndependentTargetShapeTests.TEXT

    def text(self, observable="file_change", subject="/tmp/tiny.status"):
        head, rest = self.BASE.split("[adapter]", 1)
        rest = rest.split("[[artifact]]", 1)[1]
        return (head + f'''[adapter]
kind = "blackbox"
observable = "{observable}"
subject = "{subject}"
poll_us = 500
timeout_ms = 4000
[[artifact]]''' + rest)

    def load(self, text):
        return IndependentTargetShapeTests().write(text)

    def test_blackbox_file_loads_at_level_zero_with_a_watcher_in_the_script(self):
        import guest_script
        target = rl.load(self.load(self.text()))
        self.assertEqual(target.adapter_level, 0)
        script = guest_script.render(target)
        subprocess.run(["sh", "-n"], input=script.encode(), check=True)
        self.assertIn('"$bin/chaoslab_watch" file_change /tmp/tiny.status 500 4000', script)
        self.assertLess(script.index("chaoslab_watch"), script.index("if [ \"$copies\" -gt 0 ]"))

    def test_process_exit_subject_must_be_a_started_process(self):
        with self.assertRaisesRegex(rl.RulesError, "subject"):
            rl.load(self.load(self.text("process_exit", "nobody")))
        self.assertEqual(rl.load(self.load(self.text("process_exit", "worker"))).adapter_level, 0)

    def test_file_change_subject_must_be_a_tmp_path(self):
        with self.assertRaisesRegex(rl.RulesError, "subject"):
            rl.load(self.load(self.text("file_change", "/etc/passwd")))

    def test_blackbox_verdict_carries_the_polling_uncertainty(self):
        import probe
        fault = "FAULT_CLOCK hz=2000000000 before=1000000000,5000,1000000100 after=1000000200,5400,1000000300\n"
        stamp = "CHAOSLAB_PROBE hz=2000000000 before=1039000300 cycles=%d after=1039000400\n" % (5400 + 78_000_000)
        self.assertEqual(probe.stop_within(fault, stamp, 40, "INCONCLUSIVE")["verdict"], "PASS")
        self.assertEqual(probe.stop_within(fault, stamp, 40, "INCONCLUSIVE", extra_ns=2_000_000)["verdict"],
                         "INCONCLUSIVE")


class GuestScriptTests(unittest.TestCase):
    def test_bundled_script_is_valid_shell_and_has_the_original_steps_in_order(self):
        import guest_script
        script = guest_script.render(rl.load(BUNDLED))
        subprocess.run(["sh", "-n"], input=script.encode(), check=True)
        order = [script.index(token) for token in
                 ('"$bin/safety_supervisor"', '"$bin/$build"', '"$bin/nav"', '"$bin/injector_lease"',
                  '"$bin/d7_actuator" observe', '"$bin/inject"', '"$bin/inject" shutdown')]
        self.assertEqual(order, sorted(order))

    def test_script_matches_the_hand_written_d7_runner_semantics(self):
        import guest_script
        script = guest_script.render(rl.load(BUNDLED))
        for needle in ('mkdir "$dir"', 'trap cleanup EXIT', 'SUPERVISOR_READY pid=$pid_sup',
                       'start=$((${marker##*t_ns=} + 500000000))', '$((start+5000000))',
                       'wait "$pid_observer"', 'sleep 0.2', 'cp /tmp/motor.csv motor.csv'):
            self.assertIn(needle, script)


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = chaoslab_cli.main(list(argv))
        return code, out.getvalue()

    def test_bad_rules_file_exits_three_naming_the_key_before_any_run(self):
        bad = mutate('name = "navmotor"', 'name = "navmotor"\nspeling = 1')
        out = Path(tempfile.mkdtemp())
        code, text = self.run_cli("run", "--suite", "safety", "--target", str(bad), "--seed", "1", "--out", str(out))
        self.assertEqual(code, 3)
        self.assertIn("speling", text)
        self.assertEqual(list(out.iterdir()), [])

    def test_missing_rules_file_exits_three(self):
        code, text = self.run_cli("run", "--suite", "safety", "--target", "/no/such.toml", "--seed", "1",
                                  "--out", tempfile.mkdtemp())
        self.assertEqual(code, 3)


class NoSpecialCasingTests(unittest.TestCase):
    PIPELINE = ("suite_verdict.py", "evidence_report.py", "timeline.py", "chaoslab_cli.py", "supervised_campaign.py",
                "rules.py", "guest_script.py", "probe.py", "adapters.py")
    FORBIDDEN = re.compile(r"motor_buggy|motor_fixed|motor_watchdog|safety_supervisor|nav\.pid|\"kill\"|'kill'|freeze")

    def test_pipeline_code_names_no_navmotor_programs(self):
        files = [ROOT / "host" / n for n in self.PIPELINE if (ROOT / "host" / n).exists()]
        files += [ROOT / "chaoslab", ROOT / "scripts" / "run_supervised_campaign.sh"]
        self.assertGreaterEqual(len(files), 7)
        hits = [f"{f.name}:{i}: {line.strip()}" for f in files for i, line in enumerate(f.read_text().splitlines(), 1)
                if self.FORBIDDEN.search(line)]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()


class QualifiedFlagTests(unittest.TestCase):
    """The campaign's qualified flag must stay exactly as strict as the original D7 rule, declared in the rules file."""

    def row(self, build, **kw):
        base = dict(build=build, R1="PASS", R2="PASS", actuator_R1="PASS", actuator_cause=2, error="", prefault_stops=0)
        base.update(kw)
        return base

    def test_expected_cause_is_declared_in_the_bundled_file(self):
        self.assertEqual(rl.load(BUNDLED).rule("actuator_R1")["expect_cause"], 2)

    def test_expect_cause_only_on_latch_rules(self):
        with self.assertRaises(rl.RulesError) as caught:
            rl.load(mutate('limit_ms = 50\nspec_key = "r1_motor_stop_ms"\nverdict_on_missing = "INCONCLUSIVE"\n\n[[rules]]\nid = "R2"',
                           'limit_ms = 50\nspec_key = "r1_motor_stop_ms"\nexpect_cause = 2\nverdict_on_missing = "INCONCLUSIVE"\n\n[[rules]]\nid = "R2"'))
        self.assertIn("expect_cause", str(caught.exception))

    def test_qualified_matches_the_original_d7_rule(self):
        import supervised_campaign as sc
        t = rl.load(BUNDLED)
        self.assertTrue(sc.qualified(t, self.row("motor_fixed")))
        self.assertTrue(sc.qualified(t, self.row("motor_buggy", R1="FAIL")))
        self.assertFalse(sc.qualified(t, self.row("motor_fixed", actuator_cause=4)))
        self.assertFalse(sc.qualified(t, self.row("motor_buggy", R1="FAIL", actuator_cause=4)))
        self.assertFalse(sc.qualified(t, self.row("motor_buggy", R1="FAIL", R2="FAIL")))
        self.assertFalse(sc.qualified(t, self.row("motor_buggy", R1="FAIL", actuator_R1="FAIL")))
        self.assertFalse(sc.qualified(t, self.row("motor_buggy", R1="PASS")))
        self.assertFalse(sc.qualified(t, self.row("motor_fixed", prefault_stops=1)))
        self.assertFalse(sc.qualified(t, self.row("motor_fixed", error="x")))
        self.assertFalse(sc.qualified(t, self.row("motor_fixed", actuator_cause=None)))


class FaultCoverageTests(unittest.TestCase):
    """Audit fix: every declared fault must be covered by at least one rule, or the loader refuses the file."""

    def test_fault_with_no_rule_is_rejected(self):
        text = BUNDLED.read_text()
        for rid in ("R1", "R2", "actuator_R1"):
            text = text.replace(f'id = "{rid}"', f'id = "{rid}"\nfaults = ["kill"]', 1)
        path = scratch() / "uncovered.toml"
        path.write_text(text)
        with self.assertRaises(rl.RulesError) as caught:
            rl.load(path)
        self.assertIn("freeze", str(caught.exception))

    def test_bundled_files_cover_every_fault(self):
        for path in [BUNDLED, *sorted((ROOT / "targets" / "h1_heater").glob("*.toml"))]:
            rl.load(path)


class MinimumTrialsDeclarationTests(unittest.TestCase):
    def test_default_is_declared_and_positive(self):
        self.assertEqual(rl.load(BUNDLED).campaign["min_trials"], 30)

    def test_declared_value_is_read_and_must_be_positive_integer(self):
        path = mutate("min_trials = 30", "min_trials = 50")
        self.assertEqual(rl.load(path).campaign["min_trials"], 50)
        for bad in ("0", "-3", "true", '"x"', "2.5"):
            with self.assertRaises(rl.RulesError) as caught:
                rl.load(mutate("min_trials = 30", f"min_trials = {bad}"))
            self.assertIn("min_trials", str(caught.exception))
