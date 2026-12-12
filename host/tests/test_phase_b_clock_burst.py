"""Checks for the guest/WSL dual-clock probe transport."""
import unittest

from clock_burst import decode_sample, describe, order_window


class ClockBurstTests(unittest.TestCase):
    def test_parse_echo_requires_matching_sequence_and_ordered_clocks(self):
        sample = decode_sample(b"7 1000 4000 1010 2000000000", 7, 500, 520)
        self.assertEqual((sample.guest_before, sample.guest_after), (1000, 1010))
        for reply in (
            b"6 1000 4000 1010 2000000000",
            b"7 1011 4000 1010 2000000000",
            b"7 1000 4000 1010 0",
            b"7 1000 4000 1010 2000000000 extra",
        ):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                decode_sample(reply, 7, 500, 520)

    def test_reports_clock_disagreement_as_bounds(self):
        start = decode_sample(b"1 1000 4000 1010 2000000000", 1, 500, 520)
        end = decode_sample(b"2 2000 6040 2010 2000000000", 2, 1500, 1520)
        summary = describe([start, end])
        self.assertEqual(summary["cycle_minus_guest_ns"], [10, 30])
        self.assertEqual(summary["guest_over_host_ratio"], [990 / 1020, 1010 / 980])
        self.assertEqual(summary["largest_probe_bracket_ns"], 20)

    def test_ordering_requires_definitely_earlier_and_later_probes(self):
        start = decode_sample(b"1 1000 4000 1010 2000000000", 1, 500, 520)
        end = decode_sample(b"2 2000 6040 2010 2000000000", 2, 1500, 1520)
        self.assertEqual(order_window([start, end], 1500), (500, 1520))
        with self.assertRaises(ValueError):
            order_window([start, end], 1005)

    def test_frequency_change_and_cycle_regression_fail(self):
        start = decode_sample(b"1 1000 4000 1010 2000000000", 1, 500, 520)
        for data in (b"2 2000 6040 2010 1000000000", b"2 2000 3999 2010 2000000000"):
            end = decode_sample(data, 2, 1500, 1520)
            with self.subTest(data=data), self.assertRaises(ValueError):
                describe([start, end])
