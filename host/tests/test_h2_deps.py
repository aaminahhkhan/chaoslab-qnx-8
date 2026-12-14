"""Dependency faults: a hung message server, a stuck resource manager, a lock held by a hung owner, memory exhaustion,
and priority inversion. Each rules file must load through the strict loader and say exactly what the tests below pin:
the fault hits the dependency (not the feeder), the planted bug is a feeder whose heartbeat lies, the guard is the
unchanged heater guard, and the inversion variant differs only in the mutex protocol. Compiling with qcc is checked
when the QNX SDK is present (never in CI); no verdict comes from these tests."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
H2 = ROOT / "targets" / "h2_deps"
sys.path.insert(0, str(ROOT / "host"))
import rules  # noqa: E402

DEPENDENCY = {   # rules file -> (dependency step id, its source, feeder flag, fault signals)
    "h2_ipc.toml": ("server", "sensor_server.c", "-DDEP_IPC", {"SIGSTOP", "SIGKILL"}),
    "h2_rm.toml": ("rm", "sensor_rm.c", "-DDEP_RM", {"SIGSTOP", "SIGKILL"}),
    "h2_lock.toml": ("holder", "lock_holder.c", "-DDEP_LOCK", {"SIGUSR1"}),
    "h2_mem.toml": ("feeder", None, "-DDEP_MEM", {"SIGUSR1"}),   # the leak is inside the feeder
}


def load(name):
    return rules.load(H2 / name)


class DependencyRules(unittest.TestCase):
    def test_each_dependency_rules_file(self):
        for name, (dep, source, flag, signals) in DEPENDENCY.items():
            with self.subTest(name):
                t = load(name)
                self.assertEqual(t.planner, dep, "the fault must hit the dependency")
                arts = {a["id"]: a for a in t.artifacts}
                if source:
                    self.assertEqual(Path(arts[dep]["source"]).name, source)
                else:
                    self.assertEqual(set(arts), {"guard"})
                self.assertEqual(Path(arts["guard"]["source"]), (ROOT / "targets/h1_heater/heater_guard.c").resolve())
                self.assertEqual(arts["guard"]["flags"], ["-DPOLL_MS=5"])
                builds = {b["name"]: b for b in t.builds}
                self.assertEqual(builds["feeder_lying"]["role"], "planted_bug")
                self.assertEqual(builds["feeder_lying"]["flags"], [flag, "-DLYING_HEARTBEAT"])
                self.assertEqual(builds["feeder_honest"]["role"], "candidate")
                self.assertEqual(builds["feeder_honest"]["flags"], [flag])
                for b in builds.values():
                    self.assertEqual(Path(b["source"]).name, "feeder_dep.c")
                self.assertEqual({f["signal"] for f in t.faults}, signals)
                stop = t.rule("stop")
                self.assertEqual((stop["kind"], stop["limit_ms"], stop["verdict_on_missing"]), ("stop_within", 50, "FAIL"))
                self.assertEqual(t.rule("no_false_trip")["verdict_on_missing"], "INCONCLUSIVE")
                for l in t.loads:
                    self.assertLessEqual(l["priority"], 49, "ordinary load stays below the dependency (50)")
                order = [s.get("id") for s in t.steps if s["op"] == "start"]
                self.assertEqual(order, ([dep] if source else []) + ["feeder", "guard"])

    def test_no_system_wide_memory_hog(self):
        self.assertFalse((H2 / "memhog.c").exists(), "system-wide exhaustion also starves the harness")
        self.assertIn("setrlimit(RLIMIT_AS", (H2 / "feeder_dep.c").read_text())


class InversionRules(unittest.TestCase):
    def test_inversion_rules_file(self):
        t = load("h2_inversion.toml")
        self.assertEqual(t.planner, "feeder")
        builds = {b["name"]: b for b in t.builds}
        self.assertEqual(builds["guard_no_inherit"]["flags"], ["-DMUTEX_PROTOCOL=PTHREAD_PRIO_NONE", "-DH2_SHMEM_FILES"])
        self.assertEqual(builds["guard_no_inherit"]["role"], "planted_bug")
        self.assertEqual(builds["guard_inherit"]["flags"], ["-DMUTEX_PROTOCOL=PTHREAD_PRIO_INHERIT", "-DH2_SHMEM_FILES"])
        self.assertEqual(builds["guard_inherit"]["role"], "candidate")
        arts = {a["id"]: (Path(a["source"]).name, a["flags"]) for a in t.artifacts}
        self.assertEqual(arts, {"feeder": ("feeder_dep.c", ["-DDEP_NONE", "-DH2_SHMEM_FILES"]), "locker": ("locker.c", [])})
        self.assertEqual(t.stale_files, ["/dev/shmem/h2_beat", "/dev/shmem/h2_safe"], "inversion files stay off the disk")
        loads = {l["id"]: l for l in t.loads}
        locker = int(re.search(r"#define LOCKER_PRIORITY (\d+)", (H2 / "locker.c").read_text()).group(1))
        above = [l for l in loads.values() if l["copies"] >= 2 and locker < l["priority"] < 52]
        self.assertTrue(above, "needs medium load on both vCPUs between the locker and the feeder")
        self.assertTrue(any(l["copies"] == 0 for l in loads.values()))
        self.assertEqual(t.rule("stop")["verdict_on_missing"], "FAIL")
        self.assertEqual([s.get("id") for s in t.steps if s["op"] == "start"], ["feeder", "guard", "locker"])


class TimerPulsePriority(unittest.TestCase):
    def test_new_targets_never_create_inherited_priority_pulses(self):
        for path in sorted(H2.glob("*.[ch]")):
            self.assertNotIn("SIGEV_PULSE_PRIO_INHERIT", path.read_text(), path.name)


class SharedLayouts(unittest.TestCase):
    def test_lock_layout_matches(self):
        line = "typedef struct { pthread_mutex_t lock; uint64_t value; } h2_shared_t;"
        self.assertIn(line, (H2 / "lock_holder.c").read_text())
        self.assertIn(line, (H2 / "feeder_dep.c").read_text())

    def test_inversion_layout_matches(self):
        line = "typedef struct { pthread_mutex_t lock; uint64_t logged; } h2_inv_t;"
        self.assertIn(line, (H2 / "guard_inversion.c").read_text())
        self.assertIn(line, (H2 / "locker.c").read_text())


class CompileWithQcc(unittest.TestCase):
    def test_every_program_compiles_for_both_architectures(self):
        env_file = Path.home() / "qnx800" / "qnxsdp-env.sh"
        if not env_file.is_file() or env_file.stat().st_size == 0 or not shutil.which("bash"):
            self.skipTest("no QNX SDK on this machine")
        jobs = []
        for name in list(DEPENDENCY) + ["h2_inversion.toml"]:
            t = load(name)
            for item in t.artifacts + t.builds:
                jobs.append((item["source"], item["flags"]))
        with tempfile.TemporaryDirectory() as tmp:
            for variant in ("gcc_ntox86_64", "gcc_ntoaarch64le"):
                for source, flags in jobs:
                    cmd = (f'source "{env_file}" >/dev/null && qcc -V{variant} -Wall -Wextra -Werror -O2 '
                           f'-I"{ROOT / "target"}" {" ".join(flags)} -o "{tmp}/x" "{source}"')
                    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=dict(os.environ))
                    self.assertEqual(r.returncode, 0, f"{variant} {source} {flags}: {r.stderr[-400:]}")


if __name__ == "__main__":
    unittest.main()
