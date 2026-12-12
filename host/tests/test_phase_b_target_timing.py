"""Structural checks of the active Watchdog V2 target entry points."""
from pathlib import Path
import re
import unittest

TARGET = Path(__file__).resolve().parents[2] / "target"
ACTIVE_PATHS = ("motor_watchdog_v2.c", "nav.c", "inject.c",
                "load_marker.c", "trial_deadline.h", "hog_ms.c")


def source(name):
    return re.sub(r"/\*.*?\*/|//[^\n]*", "", (TARGET / name).read_text(), flags=re.S)


class TargetTimingContract(unittest.TestCase):
    def test_no_sleep_calls_in_active_control_and_fault_paths(self):
        for filename in ACTIVE_PATHS:
            with self.subTest(filename=filename):
                self.assertNotRegex(source(filename), r"\b(?:sleep|usleep|nanosleep|clock_nanosleep)\s*\(")

    def test_startup_rejects_failed_or_unverified_policy_before_ipc(self):
        for name in ("motor_watchdog_v2.c", "nav.c", "inject.c", "load_marker.c"):
            with self.subTest(name=name):
                main = source(name).split("int main(", 1)[1]
                before_ipc = re.split(r"\bname_(?:open|attach)\s*\(", main, maxsplit=1)[0]
                self.assertRegex(before_ipc, r"if\s*\(\s*configure_fifo\([^;]+\)\s*!=\s*0\s*\)")
                self.assertIn("return 1;", before_ipc)

    def test_targets_have_no_unwrapped_outbound_message(self):
        for name in ("nav.c", "inject.c", "load_marker.c", "hog_ms.c"):
            with self.subTest(name=name):
                self.assertNotRegex(source(name), r"\bMsgSend\s*\(")
