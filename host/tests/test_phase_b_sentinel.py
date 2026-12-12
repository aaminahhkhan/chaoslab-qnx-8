import unittest

from sentinel import analyze, next_slot


class SentinelCadenceTests(unittest.TestCase):
    def test_late_observer_skips_backlog_on_original_1ms_grid(self):
        self.assertEqual(next_slot(1_000_000, 4_250_000), 5_000_000)

    def test_counts_skipped_slots_and_capture_gaps(self):
        result = analyze([(1_000_000, 1_100_000), (2_000_000, 2_200_000),
                          (5_000_000, 5_150_000)])
        self.assertEqual(result["missed_slots"], 2)
        self.assertEqual(result["max_gap_ns"], 2_950_000)

    def test_regressing_clock_is_invalid(self):
        with self.assertRaises(ValueError):
            analyze([(1_000_000, 5_100_000), (2_000_000, 2_200_000)])
