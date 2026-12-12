import unittest

from d1_cross_cpu import check_pair


class CrossCpuReferenceTests(unittest.TestCase):
    def test_clock_conversion_keeps_monotonic_bracket(self):
        result = check_pair(0, 1, 0, 1, 100, 200, 110,
                            20_000_100, 40_000_200, 20_000_110, 2_000_000_000)
        self.assertEqual(result["guest_elapsed_ns"], [19_999_990, 20_000_010])
        self.assertEqual(result["cycle_elapsed_ns"], 20_000_000)
        self.assertTrue(result["within_d1_allowance"])

    def test_qnx_reported_cpu_must_match_requested_runmask(self):
        with self.assertRaises(ValueError):
            check_pair(0, 1, 0, 0, 100, 200, 110,
                       20_000_100, 40_000_200, 20_000_110, 2_000_000_000)

    def test_divergent_counter_fails_d1_gate(self):
        result = check_pair(0, 1, 0, 1, 100, 200, 110,
                            20_000_100, 60_000_200, 20_000_110, 2_000_000_000)
        self.assertFalse(result["within_d1_allowance"])
