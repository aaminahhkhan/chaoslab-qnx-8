"""Diagnostic for the HP clock question: rates of the target's clocks against the host's, from probe lines. Exact parsing only; too little data is refused."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import clock_rate_check as c

GOOD = ["cycles_per_sec=3500000000",
        "sample 0 mono_ns=1000000000 cycles_ns=1000000000 real_ns=5000000000",
        "sample 1 mono_ns=5000000000 cycles_ns=5100000000 real_ns=9000000000",
        "sample 2 mono_ns=9000000000 cycles_ns=9200000000 real_ns=13000000000"]
HOST = [(0, 0), (5_250_000_000, 5_250_000_000), (10_500_000_000, 10_500_000_000)]   # (host monotonic ns, host realtime ns) at each line


class ParseTests(unittest.TestCase):
    def test_parses_samples(self):
        s = c.parse_samples(GOOD)
        self.assertEqual(len(s), 3)
        self.assertEqual(s[1], {"mono_ns": 5000000000, "cycles_ns": 5100000000, "real_ns": 9000000000})

    def test_duplicate_key_is_refused(self):
        with self.assertRaises(c.ClockCheckError):
            c.parse_samples(["sample 0 mono_ns=1 mono_ns=2 cycles_ns=3 real_ns=4"])

    def test_missing_key_is_refused(self):
        with self.assertRaises(c.ClockCheckError):
            c.parse_samples(["sample 0 mono_ns=1 cycles_ns=3"])

    def test_a_quoted_line_is_not_a_sample(self):
        self.assertEqual(c.parse_samples(['echo "sample 0 mono_ns=1 cycles_ns=2 real_ns=3"', "noise"]), [])

    def test_non_numeric_is_refused(self):
        with self.assertRaises(c.ClockCheckError):
            c.parse_samples(["sample 0 mono_ns=x cycles_ns=3 real_ns=4"])


class RateTests(unittest.TestCase):
    def test_rates_are_target_elapsed_over_host_elapsed(self):
        r = c.rates(c.parse_samples(GOOD), HOST)
        self.assertAlmostEqual(r["mono_ns"], 8_000_000_000 / 10_500_000_000, places=6)
        self.assertAlmostEqual(r["cycles_ns"], 8_200_000_000 / 10_500_000_000, places=6)

    def test_fewer_than_three_samples_is_refused(self):
        with self.assertRaises(c.ClockCheckError):
            c.rates(c.parse_samples(GOOD)[:2], HOST[:2])

    def test_non_increasing_target_clock_is_refused(self):
        bad = c.parse_samples(GOOD)
        bad[2]["mono_ns"] = bad[1]["mono_ns"]
        with self.assertRaises(c.ClockCheckError):
            c.rates(bad, HOST)

    def test_sample_and_host_counts_must_match(self):
        with self.assertRaises(c.ClockCheckError):
            c.rates(c.parse_samples(GOOD), HOST[:2])

    def test_span_shorter_than_ten_seconds_is_refused(self):
        short = [(0, 0), (1_000_000_000, 1_000_000_000), (2_000_000_000, 2_000_000_000)]
        with self.assertRaises(c.ClockCheckError):
            c.rates(c.parse_samples(GOOD), short)


if __name__ == "__main__":
    unittest.main()
