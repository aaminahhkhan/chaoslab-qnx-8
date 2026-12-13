"""The priorities stated in docs/use_case_actuator.md must equal the ones the target programs set, read from their sources."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def source(name):
    return (ROOT / "target" / name).read_text()


def number(pattern, text):
    match = re.search(pattern, text)
    assert match, pattern
    return int(match.group(1))


class PriorityClaims(unittest.TestCase):
    def test_document_matches_the_sources(self):
        supervision = source("supervision.h")
        actual = {
            "supervisor": number(r"SUPERVISOR_PRIORITY\s*=\s*(\d+)", supervision),
            "injector": number(r'configure_fifo\("inject",\s*(\d+)\)', source("inject.c")),
            "motor": number(r"#define MOTOR_PRIO\s+(\d+)", source("motor_watchdog_v2.c")),
            "nav": number(r"#define NAV_PRIO\s+(\d+)", source("nav.c")),
            "robot": number(r"ROBOT_PRIORITY\s*=\s*(\d+)", supervision),
            "command": number(r"COMMAND_SOURCE_PRIORITY\s*=\s*(\d+)", supervision),
        }
        self.assertEqual(actual["nav"], actual["robot"])    # the document groups them
        text = (ROOT / "docs" / "use_case_actuator.md").read_text()
        expected = (f"a supervisor at priority {actual['supervisor']}, an injector at {actual['injector']}, "
                    f"the motor at {actual['motor']}, navigation and the robot at {actual['robot']} "
                    f"and the command source at {actual['command']}")
        self.assertIn(expected, text)


if __name__ == "__main__":
    unittest.main()
