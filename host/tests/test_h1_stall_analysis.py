"""Exact parsing of the diagnostic feeder's WRITE_STALL lines and the pre-declared reading rule."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import h1_stall_analysis as a


class ParseTests(unittest.TestCase):
    def test_reads_exact_lines_only(self):
        text = "FEEDER_READY\nWRITE_STALL beat=29 ms=29.155\nWRITE_STALL beat=30 ms=11.000\n"
        self.assertEqual(a.parse_stalls(text), [(29, 29.155), (30, 11.0)])

    def test_quoted_or_extended_lines_are_not_stalls(self):
        for bad in ('echo "WRITE_STALL beat=1 ms=30.0"', "WRITE_STALL beat=1 ms=30.0 extra", " WRITE_STALL beat=1 ms=30.0", "WRITE_STALL beat=x ms=30.0", "WRITE_STALL ms=30.0 beat=1"):
            self.assertEqual(a.parse_stalls(bad), [], bad)

    def test_a_duplicate_beat_is_refused(self):
        with self.assertRaises(a.StallLogError):
            a.parse_stalls("WRITE_STALL beat=5 ms=30.0\nWRITE_STALL beat=5 ms=31.0\n")

    def test_rule_supports_only_when_every_false_trip_has_a_long_stall_and_no_other_trial_does(self):
        rows = [{"false_trip": True, "max_stall": 30.0}, {"false_trip": False, "max_stall": 3.0}]
        self.assertEqual(a.reading(rows, 25.0), "SUPPORTS")

    def test_rule_is_mixed_when_a_trial_without_false_trip_also_has_a_long_stall(self):
        rows = [{"false_trip": True, "max_stall": 30.0}, {"false_trip": False, "max_stall": 29.0}]
        self.assertEqual(a.reading(rows, 25.0), "MIXED")

    def test_rule_does_not_support_when_a_false_trip_has_no_long_stall(self):
        rows = [{"false_trip": True, "max_stall": 5.0}]
        self.assertEqual(a.reading(rows, 25.0), "DOES NOT SUPPORT")

    def test_no_false_trips_shows_nothing(self):
        self.assertEqual(a.reading([{"false_trip": False, "max_stall": 1.0}], 25.0), "NOTHING SHOWN")


if __name__ == "__main__":
    unittest.main()
