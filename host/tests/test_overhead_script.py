"""A6: when an overhead trial errors, the harness keeps the evidence needed to say why. The guest part of
scripts/test_phase_d_overhead.sh is run under the host shell with stub programs (this tests the script's own error
path; it is not a timing measurement and produces no numbers)."""
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "test_phase_d_overhead.sh"


def guest_part():
    text = SCRIPT.read_text()
    match = re.search(r"<<'EOF' > \"\$out/trials.raw\" 2>&1 \|\| rc=\$\?\n(.*?)\nEOF\n", text, re.S)
    assert match, "guest heredoc not found"
    return match.group(1)


def stub(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def run_guest(fault_body, schedule="7:off:0"):
    work = Path(tempfile.mkdtemp())
    stub(work / "pidin", "echo ''\n")
    for name in ("sup_on", "sup_off"):
        stub(work / name, 'echo "SUPERVISOR_READY pid=$$ chid=1"\necho "supervisor note: heartbeat late"\nsleep 30\n')
    stub(work / "robot_sim", 'echo "ROBOT_READY pid=$$ chid=2"\necho "robot note: mode changed to SAFE"\nsleep 30\n')
    stub(work / "flight_drain", 'echo "DRAIN_READY from this trial"\nsleep 30\n')
    stub(work / "flight_fault", fault_body)
    script = work / "guest.sh"
    script.write_text(guest_part() + "\n")
    proc = subprocess.run(["sh", str(script)], cwd=work, capture_output=True, text=True, timeout=60,
                          env={"PATH": f"{work}:/usr/bin:/bin", "N": "1", "COMMIT": "c", "SCHEDULE": schedule})
    return proc.stdout + proc.stderr


class TrialErrorEvidenceTests(unittest.TestCase):
    def test_an_errored_trial_carries_the_supervisor_and_robot_logs(self):
        out = run_guest('echo "FIXTURE_ERROR not_running_at_fault"\nexit 1\n')
        line = next(l for l in out.splitlines() if l.startswith("TRIAL_ERROR"))
        self.assertIn("variant=off index=7 status=1", line)
        self.assertIn("FIXTURE_ERROR not_running_at_fault", line)
        self.assertIn("sup.log:", line)
        self.assertIn("supervisor note: heartbeat late", line)
        self.assertIn("robot.log:", line)
        self.assertIn("robot note: mode changed to SAFE", line)

    def test_logs_from_an_earlier_trial_do_not_leak_into_a_later_error(self):
        # trial 1 is variant "on" (starts a drain and succeeds); trial 2 is "ring" (no drain) and errors
        body = ('if [ -f ok_once ]; then echo "FIXTURE_ERROR never_running"; exit 1; fi\n'
                'touch ok_once; echo "TRIALDATA hz=1 before=1,2,3"\n')
        out = run_guest(body, schedule="1:on:0 2:ring:0")
        line = next(l for l in out.splitlines() if l.startswith("TRIAL_ERROR"))
        self.assertIn("variant=ring index=2", line)
        self.assertNotIn("DRAIN_READY", line)

    def test_a_good_trial_line_is_unchanged(self):
        out = run_guest('echo "TRIALDATA hz=1 before=1,2,3"\n')
        self.assertIn("TRIAL variant=off index=7 hz=1 before=1,2,3", out)
        self.assertNotIn("TRIAL_ERROR", out)


if __name__ == "__main__":
    unittest.main()
