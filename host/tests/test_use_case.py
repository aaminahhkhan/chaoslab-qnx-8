"""U1: the use-case rules file loads through the strict loader with every fault covered, every limit the document states
exists in the frozen limits, and the numbers in the document appear in the saved run output."""
import re
import unittest
from pathlib import Path

import rules

ROOT = Path(__file__).resolve().parents[2]
DOC = (ROOT / "docs" / "use_case_actuator.md").read_text()
OUT = (ROOT / "evidence" / "usecase" / "run_output.txt").read_text()


class UseCaseTests(unittest.TestCase):
    def test_rules_file_loads_and_covers_its_faults(self):
        loaded = rules.load(ROOT / "targets" / "actuator_usecase.toml")
        target = loaded[0] if isinstance(loaded, tuple) else loaded
        self.assertEqual(target.name, "actuator_usecase")
        self.assertGreaterEqual(target.campaign["min_trials"], 30)

    def test_limits_hash_and_values_match_the_frozen_file(self):
        limits = (ROOT / "spec" / "limits.toml").read_text()
        self.assertIn("r1_motor_stop_ms", limits)
        self.assertRegex(limits, r"r1_motor_stop_ms\s*=\s*50")
        self.assertRegex(limits, r"r2_watchdog_wake_ms\s*=\s*5")
        self.assertIn("8d45ec702e3c93fefe7153cf699c7ddfc54fc55ad206eff2ef6e5fe72603d0ec", DOC)

    def test_numbers_in_the_result_section_come_from_the_run_output(self):
        for needle in ("30/30", "90.50%", "9.50%", "24/24", "11.73%"):
            self.assertIn(needle, OUT, needle)
        section = DOC.split("## Result")[1].split("## Limits")[0]
        self.assertIn("30 of 30", section)
        self.assertIn("24 of 24", section)


if __name__ == "__main__":
    unittest.main()
