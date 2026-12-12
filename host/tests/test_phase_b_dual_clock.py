"""Evidence that cycle conversion preserves the fault and STOP uncertainty."""
import unittest

from dual_clock import ClockStamp, latency_bounds


class DualClockTests(unittest.TestCase):
    def test_bounds_include_both_fault_endpoint_samples(self):
        result = latency_bounds(
            ClockStamp(1000, 2000, 1010), ClockStamp(1020, 2040, 1030),
            ClockStamp(2000, 4010, 2010), 2_000_000_000,
        )
        self.assertEqual(result["mono_ns"], [970, 1010])
        self.assertEqual(result["cycle_ns"], [985.0, 1005.0])
        self.assertEqual(result["cycle_minus_mono_ns"], [-25.0, 35.0])

    def test_reversed_samples_are_rejected(self):
        stamp = ClockStamp(1000, 2000, 1010)
        for invalid in (ClockStamp(1020, 1000, 1030), ClockStamp(1030, 2040, 1020)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                latency_bounds(stamp, invalid, ClockStamp(2000, 4010, 2010), 2_000_000_000)
