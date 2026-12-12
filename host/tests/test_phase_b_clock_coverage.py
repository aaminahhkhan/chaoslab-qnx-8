"""P2 coverage gates distinguish packet RTT from event-order uncertainty."""
import unittest

from clock_burst import Sample, interval_coverage


def probe(sequence, host, guest):
    return Sample(sequence, host, host + 500, guest, guest * 2, guest + 10, 2_000_000_000)


class IntervalCoverageTests(unittest.TestCase):
    def test_load_boundary_and_worst_gap_are_included(self):
        samples = [probe(1, 1000, 7000), probe(2, 3000, 9000),
                   probe(3, 8500, 14500), probe(4, 9500, 15500)]
        self.assertEqual(interval_coverage(samples, 9010, 14500), 6000)

    def test_exact_probe_time_does_not_hide_wider_interior_ordering(self):
        samples = [probe(1, 500, 6500), probe(2, 1000, 7000),
                   probe(3, 3000, 9000), probe(4, 8500, 14500)]
        self.assertEqual(interval_coverage(samples, 7005, 9005), 8000)

    def test_unbracketed_load_rejects_qualification(self):
        samples = [probe(1, 1000, 7000), probe(2, 3000, 9000)]
        with self.assertRaises(ValueError):
            interval_coverage(samples, 7005, 8500)
