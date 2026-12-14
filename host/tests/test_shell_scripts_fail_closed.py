"""H7: the guest scripts fail closed. With a guest that cannot be reached (every ssh exits 255) and a compiler that produces
nothing useful, no script may exit 0 or print a passing verdict word. Run under the host shell with stub commands; this tests the
scripts' own failure paths, never a timing or a verdict."""
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = sorted([p.name for p in (ROOT / "scripts").glob("test_*.sh")] + ["run_c_unit_tests.sh", "run_supervised_campaign.sh", "deploy.sh"])
ARGS = {"test_q4_fault.sh": ["sigint"], "test_phase_d_overhead.sh": ["2"], "run_supervised_campaign.sh": ["--target", "targets/navmotor.toml", "--seed", "1", "--cases", "1"]}
# Scripts that cannot reach a guest at all (pure host tools) are not in this list on purpose.
PASS_WORDS = ("VERDICT PASS", "INDEPENDENT_VERDICT PASS", "FAULT_RUN_OK", "DETERMINISM_OK", "\nPASS\n")


def stub(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


RESULTS = {}
# These scripts stop before their first ssh call when run in the bare stub directory (a missing local build output, a missing
# argument, or a launcher that starts `chaoslab`). They still fail closed, but this test does not show how they behave when the
# guest drops later; the live checks in evidence/robustness/ cover that for the campaign. The list must stay exact: if one of
# them starts to reach the guest, the test says so and the entry has to go.
NO_GUEST_CALL = {"run_supervised_campaign.sh", "test_q4_fault.sh", "test_q4_torn_resume.sh", "test_q5_determinism.sh", "test_watchdog_dump.sh"}


class FailClosedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp())
        for name in ("host", "scripts", "target", "targets", "spec"):
            (cls.work / name).symlink_to(ROOT / name)
        (cls.work / "results" / "runs").mkdir(parents=True)
        cls.bin = cls.work / "bin"
        cls.bin.mkdir()
        cls.calls = cls.work / "ssh_calls.txt"
        stub(cls.bin / "ssh", f"echo \"$@\" >> {cls.calls}\necho 'ssh: connect to host: Connection refused' >&2\nexit 255\n")
        stub(cls.bin / "scp", "exit 255\n")
        stub(cls.bin / "qcc", 'while [ $# -gt 0 ]; do if [ "$1" = -o ]; then : > "$2"; fi; shift; done\nexit 0\n')
        stub(cls.bin / "sleep", "exit 0\n")
        cls.home = cls.work / "home"                     # the scripts source ~/qnx800/qnxsdp-env.sh, which only exists on a machine with the SDK
        (cls.home / "qnx800").mkdir(parents=True)
        (cls.home / "qnx800" / "qnxsdp-env.sh").write_text("")

    def run_script(self, name):
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", HOME=str(self.home))
        for key in ("CHAOSLAB_QMP_SOCKET",):
            env.pop(key, None)
        self.calls.write_text("")
        return subprocess.run(["bash", str(ROOT / "scripts" / name)] + ARGS.get(name, []), cwd=self.work, env=env, capture_output=True,
                              text=True, timeout=120, stdin=subprocess.DEVNULL)

    def test_no_guest_script_passes_when_the_guest_is_unreachable(self):
        for name in SCRIPTS:
            with self.subTest(name):
                done = self.run_script(name)
                self.assertNotEqual(done.returncode, 0, f"{name} exited 0 with no guest\n{done.stdout[-400:]}")
                calls = len(self.calls.read_text().splitlines())
                RESULTS[name] = (done.returncode, calls)
                if name in NO_GUEST_CALL:
                    self.assertEqual(calls, 0, f"{name} now reaches the guest: remove it from NO_GUEST_CALL")
                else:
                    self.assertGreater(calls, 0, f"{name} never tried the guest, so this test proved nothing about it")
                for word in PASS_WORDS:
                    self.assertNotIn(word, "\n" + done.stdout, f"{name} printed a passing word with no guest")


if __name__ == "__main__":
    unittest.main()
