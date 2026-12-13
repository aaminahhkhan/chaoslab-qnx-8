"""Q3: the verdict of the resource-manager fuzz run is computed from exact key=value lines and fails closed. A manager that
died during the run is a FAIL, not an infrastructure error and never a PASS."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "q2_fuzz_verdict.py"

METRICS_BEFORE = "accepted=1\nrejected_malformed=0\nrejected_unauthorized=0\n"
METRICS_AFTER = "accepted=2\nrejected_malformed=15\nrejected_unauthorized=0\n"
STATUS = "state=RUNNING\ncause=0\n"
FUZZ_OK = "FUZZ case=a len=0 rc=-1 errno=22 OK\nFUZZ_SUMMARY cases=1 failures=0\nFUZZ_EXIT rc=0\n"


NODUMP_OK = "CLIENT_RESULT op=read uid=-1 bytes=0 calls=0 errno=2\n"


def make(**files):
    d = Path(tempfile.mkdtemp())
    defaults = {"fuzz.txt": FUZZ_OK, "metrics-before.txt": METRICS_BEFORE, "metrics-after.txt": METRICS_AFTER, "status-after.txt": STATUS, "recorder-nodump.txt": NODUMP_OK}
    defaults.update(files)
    for name, text in defaults.items():
        if text is not None:
            (d / name).write_text(text)
    return d


def verdict(d):
    return subprocess.run([sys.executable, str(SCRIPT), str(d)], capture_output=True, text=True)


class VerdictTests(unittest.TestCase):
    # C-6: reading the recorder before any dump exists must be an error (errno 2), not an empty file that looks like "no data".
    def test_c6_empty_read_before_any_dump_is_a_fail(self):
        d = make(**{"recorder-nodump.txt": "CLIENT_RESULT op=read uid=-1 bytes=0 calls=0 errno=0\n"})
        self.assertEqual(verdict(d).returncode, 1)

    def test_c6_missing_probe_is_inconclusive(self):
        self.assertEqual(verdict(make(**{"recorder-nodump.txt": None})).returncode, 2)

    def test_c6_quoted_or_duplicated_probe_line_is_not_accepted(self):
        d = make(**{"recorder-nodump.txt": "echo CLIENT_RESULT op=read uid=-1 bytes=0 calls=0 errno=2\n"})
        self.assertNotEqual(verdict(d).returncode, 0)
        d = make(**{"recorder-nodump.txt": NODUMP_OK * 2})
        self.assertNotEqual(verdict(d).returncode, 0)

    def test_clean_run_passes_with_the_limits_wording(self):
        r = verdict(make())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("not proof", r.stdout)

    def test_a_failing_case_is_a_fail(self):
        d = make(**{"fuzz.txt": "FUZZ case=a len=0 rc=0 errno=0 BAD\nFUZZ_SUMMARY cases=1 failures=1\nFUZZ_EXIT rc=1\n"})
        self.assertEqual(verdict(d).returncode, 1)

    def test_a_dead_manager_with_empty_metrics_is_a_fail_not_an_error(self):
        r = verdict(make(**{"metrics-after.txt": "", "status-after.txt": ""}))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("FAIL", r.stdout)
        self.assertNotIn("Traceback", r.stderr)

    def test_a_manager_that_is_not_running_is_a_fail(self):
        self.assertEqual(verdict(make(**{"status-after.txt": "state=STOPPED\n"})).returncode, 1)

    def test_no_malformed_input_counted_is_a_fail(self):
        self.assertEqual(verdict(make(**{"metrics-after.txt": METRICS_BEFORE})).returncode, 1)

    def test_a_missing_fuzz_summary_is_inconclusive(self):
        self.assertEqual(verdict(make(**{"fuzz.txt": "FUZZ case=a OK\n"})).returncode, 2)

    def test_a_missing_file_is_inconclusive(self):
        self.assertEqual(verdict(make(**{"fuzz.txt": None})).returncode, 2)

    def test_duplicate_keys_are_refused(self):
        self.assertEqual(verdict(make(**{"metrics-after.txt": METRICS_AFTER + "accepted=3\n"})).returncode, 2)

    def test_a_substring_is_not_a_match(self):
        # "state=RUNNING_NOT" must not be read as RUNNING
        self.assertEqual(verdict(make(**{"status-after.txt": "state=RUNNING_NOT\n"})).returncode, 1)


if __name__ == "__main__":
    unittest.main()
