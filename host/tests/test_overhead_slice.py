"""Overhead rerun of a slice: the schedule for blocks FIRST..N is exactly the tail of the full seeded schedule, and the fixture says
why the actuator was no longer running when it checks before injecting the fault."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (ROOT / "scripts" / "test_phase_d_overhead.sh").read_text()
FIXTURE = (ROOT / "target" / "tests" / "flight_fault.c").read_text()


def schedule(n, first=None):
    code = re.search(r"schedule=\$\(python3 - \"\$N\" \"\$FIRST\" <<'PY'\n(.*?)\nPY\n", SCRIPT, re.S)
    assert code, "schedule generator must take N and FIRST"
    args = [str(n)] + ([] if first is None else [str(first)])
    out = subprocess.run([sys.executable, "-", *args], input=code.group(1), capture_output=True, text=True, check=True).stdout
    return out.splitlines()


class SliceTests(unittest.TestCase):
    def test_default_is_the_full_schedule(self):
        full = schedule(6)
        self.assertEqual(len(full), 18)
        self.assertEqual(schedule(6, 1), full)

    def test_slice_is_the_tail_of_the_full_schedule(self):
        full = schedule(10)
        tail = schedule(10, 7)
        self.assertEqual(tail, [l for l in full if int(l.split(":")[0]) >= 7])
        self.assertEqual(len(tail), 12)

    def test_first_block_argument_is_read_and_validated(self):
        self.assertIn("FIRST=${2:-1}", SCRIPT)
        self.assertRegex(SCRIPT, r"FIRST.*-ge 1|1 <= FIRST|\(\( FIRST >= 1")

    def test_fixture_reports_mode_and_cause_when_not_running(self):
        match = re.search(r'if \(atomic_load\(&act->mode\) != ACTUATOR_RUNNING\) \{(.*?)\n    \}', FIXTURE, re.S)
        self.assertIsNotNone(match, "not_running_at_fault branch not found")
        branch = match.group(1)
        self.assertIn("not_running_at_fault", branch)
        self.assertIn("mode=%u", branch)
        self.assertIn("cause=%u", branch)


if __name__ == "__main__":
    unittest.main()
