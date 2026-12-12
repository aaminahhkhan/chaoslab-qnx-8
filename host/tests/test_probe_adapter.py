"""S6 adapters: exact parsing of the probe line, fail-closed verdicts, level recorded."""
import unittest

import probe

HZ = 2_000_000_000
FAULT = "FAULT_CLOCK hz=2000000000 before=1000000000,5000,1000000100 after=1000000200,5400,1000000300\n"


def line(before, cycles, after, hz=HZ):
    return f"CHAOSLAB_PROBE hz={hz} before={before} cycles={cycles} after={after}\n"


def stop_after_ms(ms):
    base = 1_000_000_300
    delta = round(ms * 1e6)
    cycles = 5400 + round(ms * 1e6 * HZ / 1e9)
    return line(base + delta, cycles, base + delta + 100)


class ParseTests(unittest.TestCase):
    def test_fault_clock_exact(self):
        hz, before, after = probe.fault_clock(FAULT)
        self.assertEqual((hz, before.before, after.after), (HZ, 1_000_000_000, 1_000_000_300))

    def test_fault_clock_missing_duplicate_or_loose(self):
        for text in ("", FAULT + FAULT, FAULT.replace("FAULT_CLOCK", "FAULT_CLOCK extra"),
                     "note: FAULT_CLOCK hz=1 before=1,2,3 after=4,5,6\n"):
            with self.assertRaises(ValueError):
                probe.fault_clock(text)

    def test_probe_lines_exact_and_no_diagnostics_accepted(self):
        self.assertEqual(len(probe.probe_records(stop_after_ms(5))), 1)
        for bad in ("CHAOSLAB_PROBE hz=1 before=1 cycles=2 after=3 x=4\n",
                    "CHAOSLAB_PROBE hz=1 before=1 cycles=2\n",
                    "# CHAOSLAB_PROBE hz=1 before=1 cycles=2 after=3\n",
                    "CHAOSLAB_PROBE hz=1 before=3 cycles=2 after=1\n",
                    "CHAOSLAB_PROBE hz=1 hz=2 before=1 cycles=2 after=3\n"):
            with self.assertRaises(ValueError, msg=bad):
                probe.probe_records(bad)


class StopWithinTests(unittest.TestCase):
    def verdict(self, probe_text, limit=40, missing="INCONCLUSIVE", fault=FAULT):
        return probe.stop_within(fault, probe_text, limit, missing)

    def test_within_limit_passes_and_late_fails(self):
        self.assertEqual(self.verdict(stop_after_ms(10))["verdict"], "PASS")
        self.assertEqual(self.verdict(stop_after_ms(80))["verdict"], "FAIL")

    def test_missing_probe_is_inconclusive_by_default_and_names_the_reason(self):
        out = self.verdict("")
        self.assertEqual(out["verdict"], "INCONCLUSIVE")
        self.assertIn("probe", out["reason"])

    def test_missing_probe_can_be_declared_a_failure_but_never_a_pass(self):
        self.assertEqual(self.verdict("", missing="FAIL")["verdict"], "FAIL")
        with self.assertRaises(ValueError):
            self.verdict("", missing="PASS")

    def test_missing_fault_record_is_inconclusive(self):
        self.assertEqual(self.verdict(stop_after_ms(5), fault="")["verdict"], "INCONCLUSIVE")

    def test_frequency_disagreement_is_inconclusive(self):
        self.assertEqual(self.verdict(line(1_000_000_400, 5500, 1_000_000_500, hz=HZ + 1))["verdict"], "INCONCLUSIVE")

    def test_interval_straddling_the_limit_is_inconclusive(self):
        self.assertEqual(self.verdict(stop_after_ms(40))["verdict"], "INCONCLUSIVE")

    def test_two_post_fault_probes_use_the_first(self):
        out = self.verdict(stop_after_ms(10) + stop_after_ms(90))
        self.assertEqual(out["verdict"], "PASS")

    def test_probe_before_the_fault_is_a_false_stop(self):
        early = line(900_000_000, 100, 900_000_050)
        out = probe.stop_within(FAULT, early + stop_after_ms(10), 40, "INCONCLUSIVE")
        self.assertEqual(out["prefault_stops"], 1)
        self.assertEqual(probe.no_false_stop(FAULT, early + stop_after_ms(10))["verdict"], "FAIL")
        self.assertEqual(probe.no_false_stop(FAULT, stop_after_ms(10))["verdict"], "PASS")
        self.assertEqual(probe.no_false_stop(FAULT, "")["verdict"], "INCONCLUSIVE")


if __name__ == "__main__":
    unittest.main()
