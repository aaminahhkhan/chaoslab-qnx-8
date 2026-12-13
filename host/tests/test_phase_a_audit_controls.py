"""Additional Phase A audit controls, added after the KVM run."""
import unittest

from chaoslab import verdict
from d1_calibration import DELAYS, read_reference
from verdict_report import assess
from matrix import evaluate

class PhaseAAuditControls(unittest.TestCase):
    def test_exact_r1_boundaries(self):
        for value, expected in ((49.999, "PASS"), (50.000, "PASS"), (50.001, "FAIL")):
            with self.subTest(value=value):
                self.assertEqual(verdict(value), expected)
                record = {"scenario_id": "boundary", "R1": expected, "stop_latency_ms": str(value)}
                result = assess([record], "R1", {"requested_trials": 1}, {}, None)
                self.assertEqual(result["failures"], int(expected == "FAIL"))

    def test_backward_marker_is_rejected(self):
        lines = []
        origin = 0
        for delay in sorted(DELAYS):
            for trial in range(1, 11):
                origin += 1_000_000_000
                sent = origin + 1_000_000
                if delay == 5 and trial == 2:
                    sent = 1_006_999_999  # Before trial 1 stopped at 1,007,000,000 ns.
                lines.extend([f"D1 {delay} {trial}", "t_ns,event,a,b",
                              f"{origin + 2_000_000},MARKER,1,{sent}",
                              f"{origin + (delay + 2) * 1_000_000},STOP,1,0"])
        with self.assertRaisesRegex(ValueError, "overlap or regress"):
            read_reference("\n".join(lines))

    def test_truncated_matrix_csv_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Incomplete motor CSV row"):
            evaluate("t_ns,event,a,b\n123,MARKER,1\n", "", 0)
