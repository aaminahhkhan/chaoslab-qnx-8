"""A Ctrl-C during a campaign ends with a plain message and exit status 130, not a Python traceback; the rows already written
stay, and the message says how to continue."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import chaoslab_cli
import supervised_campaign as sc


class InterruptTests(unittest.TestCase):
    def test_keyboard_interrupt_gives_status_130_and_a_resume_hint(self):
        err = io.StringIO()
        with mock.patch.object(sc, "main", side_effect=KeyboardInterrupt), contextlib.redirect_stderr(err):
            status = sc.cli(["--cases", "1"])
        self.assertEqual(status, 130)
        text = err.getvalue()
        self.assertIn("interrupted", text)
        self.assertIn("--resume", text)
        self.assertNotIn("Traceback", text)

    def test_normal_status_passes_through(self):
        for code in (0, 1):
            with mock.patch.object(sc, "main", return_value=code):
                self.assertEqual(sc.cli([]), code)


class FakeCampaign:
    """The child process: the first wait() is interrupted (the terminal's Ctrl-C), the second returns the child's own status."""
    def __init__(self):
        self.calls = 0

    def wait(self):
        self.calls += 1
        if self.calls == 1:
            raise KeyboardInterrupt
        return 130

    def poll(self):
        return None


class CliInterruptTests(unittest.TestCase):
    def test_chaoslab_run_ends_with_130_and_no_traceback_when_interrupted(self):
        fake = FakeCampaign()
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(chaoslab_cli.subprocess, "Popen", return_value=fake), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = chaoslab_cli.main(["run", "--suite", "safety", "--seed", "1", "--cases", "3", "--out", str(Path(d) / "o")])
        self.assertEqual(code, 130)
        self.assertEqual(fake.calls, 2)                       # it waited for the child to finish its own cleanup
        text = out.getvalue() + err.getvalue()
        self.assertIn("interrupted", text)
        self.assertIn("--resume", text)
        self.assertNotIn("Traceback", text)


if __name__ == "__main__":
    unittest.main()
