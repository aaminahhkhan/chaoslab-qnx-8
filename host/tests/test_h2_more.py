"""Three more fault targets: the memory leak with most of the cap taken at start (so the fault itself is quick), a step
of the wall clock during a trial, and a short heartbeat gap that a correct guard must ride out. Rules files
must load strictly and say exactly what is pinned here; programs compile with qcc when the SDK is present."""
import os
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

SHMEM = ["/dev/shmem/h2_beat", "/dev/shmem/h2_safe"]


class MemPreleak(unittest.TestCase):
    def test_rules(self):
        t = rules.load(H2 / "h2_mem_preleak.toml")
        b = {x["name"]: x["flags"] for x in t.builds}
        self.assertEqual(b, {"feeder_lying": ["-DDEP_MEM", "-DMEM_PRELEAK", "-DLYING_HEARTBEAT"],
                             "feeder_honest": ["-DDEP_MEM", "-DMEM_PRELEAK"]})
        self.assertEqual(t.planner, "feeder")
        self.assertIn("MEM_PRELEAK", (H2 / "feeder_dep.c").read_text())


class ClockStep(unittest.TestCase):
    def test_rules(self):
        t = rules.load(H2 / "h2_clockstep.toml")
        self.assertEqual(t.planner, "clockstep")
        b = {x["name"]: (x["role"], x["flags"]) for x in t.builds}
        self.assertEqual(b["guard_wallclock"], ("planted_bug", ["-DGUARD_CLOCK=CLOCK_REALTIME", "-DSTALE_MS=25", "-DH2_SHMEM_FILES"]))
        self.assertEqual(b["guard_monotonic"], ("candidate", ["-DGUARD_CLOCK=CLOCK_MONOTONIC", "-DSTALE_MS=25", "-DH2_SHMEM_FILES"]))
        steps = [s for s in t.steps if s["op"] == "start"]
        self.assertEqual([s["id"] for s in steps], ["feeder", "guard", "clockstep"])
        self.assertEqual(steps[2]["args"], ["${pid.feeder}"])
        self.assertEqual({f["signal"] for f in t.faults}, {"SIGUSR1"})
        self.assertEqual(t.stale_files, SHMEM)
        stop = t.rule("stop")
        self.assertEqual((stop["kind"], stop["limit_ms"], stop["verdict_on_missing"]), ("stop_within", 50, "FAIL"))

    def test_helper_puts_the_clock_back(self):
        text = (H2 / "clockstep.c").read_text()
        self.assertEqual(text.count("clock_settime(CLOCK_REALTIME"), 1)
        self.assertEqual((text.count("shift_wall(-STEP_S)"), text.count("shift_wall(STEP_S)")), (1, 1),
                         "one step back, one step forward again")
        self.assertNotIn("clock_settime(CLOCK_MONOTONIC", text)
        self.assertIn("STEP_S", text)


class LostBeats(unittest.TestCase):
    def test_rules(self):
        t = rules.load(H2 / "h2_lostbeat.toml")
        self.assertEqual(t.planner, "beatgap")
        b = {x["name"]: (x["role"], x["flags"]) for x in t.builds}
        self.assertEqual(b["guard_jumpy"], ("planted_bug", ["-DGUARD_CLOCK=CLOCK_MONOTONIC", "-DSTALE_MS=12", "-DH2_SHMEM_FILES"]))
        self.assertEqual(b["guard_patient"], ("candidate", ["-DGUARD_CLOCK=CLOCK_MONOTONIC", "-DSTALE_MS=40", "-DH2_SHMEM_FILES"]))
        r = t.rule("not_early")
        self.assertEqual((r["kind"], r["limit_ms"], r["verdict_on_missing"]), ("stop_not_before", 200, "FAIL"))
        self.assertEqual(t.detected_by("guard_jumpy"), "not_early")
        steps = [s for s in t.steps if s["op"] == "start"]
        self.assertEqual([s["id"] for s in steps], ["feeder", "guard", "beatgap"])
        self.assertEqual(t.stale_files, SHMEM)

    def test_gap_is_shorter_than_the_patient_limit_and_the_kill_comes_after_the_rule_limit(self):
        text = (H2 / "beatgap.c").read_text()
        self.assertIn("#define PAUSE_MS 18", text)       # beat gap 18 to 28 ms: always over 12, under 40
        self.assertIn("#define KILL_AFTER_MS 300", text)  # the real failure comes after not_early's 200 ms


class Compile(unittest.TestCase):
    def test_compile_both_architectures(self):
        env_file = Path.home() / "qnx800" / "qnxsdp-env.sh"
        if not env_file.is_file() or env_file.stat().st_size == 0 or not shutil.which("bash"):
            self.skipTest("no QNX SDK on this machine")
        jobs = []
        for name in ("h2_mem_preleak.toml", "h2_clockstep.toml", "h2_lostbeat.toml"):
            t = rules.load(H2 / name)
            jobs += [(i["source"], i["flags"]) for i in t.artifacts + t.builds]
        with tempfile.TemporaryDirectory() as tmp:
            for variant in ("gcc_ntox86_64", "gcc_ntoaarch64le"):
                for source, flags in jobs:
                    cmd = (f'source "{env_file}" >/dev/null && qcc -V{variant} -Wall -Wextra -Werror -O2 '
                           f'-I"{ROOT / "target"}" {" ".join(flags)} -o "{tmp}/x" "{source}"')
                    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=dict(os.environ))
                    self.assertEqual(r.returncode, 0, f"{variant} {source} {flags}: {r.stderr[-400:]}")


if __name__ == "__main__":
    unittest.main()
