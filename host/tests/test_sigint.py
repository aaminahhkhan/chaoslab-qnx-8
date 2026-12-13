"""A Ctrl-C during a campaign ends with a plain message and exit status 130, not a Python traceback; the rows already written
stay, and the message says how to continue."""
import contextlib
import io
import unittest
from unittest import mock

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


if __name__ == "__main__":
    unittest.main()
