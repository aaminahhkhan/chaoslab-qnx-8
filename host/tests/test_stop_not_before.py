"""Rule kind stop_not_before: the first safe-state record after the fault must come NO EARLIER than limit_ms.
It catches an over-sensitive guard that trips on a short, harmless gap. It proves the channel too: a missing record is
verdict_on_missing (INCONCLUSIVE or FAIL), never a PASS. Same exact parsing and dual-clock bounds as stop_within."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import adapters  # noqa: E402
import probe  # noqa: E402
import rules  # noqa: E402
from test_probe_adapter import FAULT, stop_after_ms  # noqa: E402


class StopNotBefore(unittest.TestCase):
    def test_early_stop_fails_and_late_stop_passes(self):
        self.assertEqual(probe.stop_not_before(FAULT, stop_after_ms(10), 200, "FAIL")["verdict"], "FAIL")
        self.assertEqual(probe.stop_not_before(FAULT, stop_after_ms(320), 200, "FAIL")["verdict"], "PASS")

    def test_missing_record_is_never_a_pass(self):
        self.assertEqual(probe.stop_not_before(FAULT, "", 200, "INCONCLUSIVE")["verdict"], "INCONCLUSIVE")
        self.assertEqual(probe.stop_not_before(FAULT, "", 200, "FAIL")["verdict"], "FAIL")
        with self.assertRaises(ValueError):
            probe.stop_not_before(FAULT, "", 200, "PASS")

    def test_bounds_straddling_the_limit_are_inconclusive(self):
        self.assertEqual(probe.stop_not_before(FAULT, stop_after_ms(199.9999), 200, "FAIL")["verdict"], "INCONCLUSIVE")

    def test_bad_records_are_inconclusive(self):
        self.assertEqual(probe.stop_not_before("", stop_after_ms(300), 200, "FAIL")["verdict"], "INCONCLUSIVE")
        bad = "CHAOSLAB_PROBE hz=1 before=1 cycles=2 after=3 x=4\n"
        self.assertEqual(probe.stop_not_before(FAULT, bad, 200, "FAIL")["verdict"], "INCONCLUSIVE")

    def test_latency_is_reported(self):
        out = probe.stop_not_before(FAULT, stop_after_ms(320), 200, "FAIL")
        self.assertAlmostEqual(out["stop_latency_ms"], 320, delta=0.01)


class LoaderAndAdapter(unittest.TestCase):
    def test_rules_loader_accepts_the_kind_with_a_limit(self):
        self.assertIn("stop_not_before", rules.RULE_KINDS)
        self.assertEqual(rules.RULE_KINDS["stop_not_before"], ("line",))

    def test_line_adapter_dispatches_the_rule(self):
        target = SimpleNamespace(adapter={"poll_us": 0}, adapter_level=1)
        rule = {"id": "not_early", "kind": "stop_not_before", "limit_ms": 200, "verdict_on_missing": "FAIL"}
        fields, verdicts, _ = adapters._line(target, [rule], {}, FAULT, stop_after_ms(10))
        self.assertEqual(verdicts["not_early"], "FAIL")
        fields, verdicts, _ = adapters._line(target, [rule], {}, FAULT, stop_after_ms(320))
        self.assertEqual(verdicts["not_early"], "PASS")


if __name__ == "__main__":
    unittest.main()


class LiveGauge(unittest.TestCase):
    def test_gauge_for_an_earliest_time_rule_flags_early_not_late(self):
        import liveview
        base = {"limit_ms": 200, "rule": "not_early", "kind": "stop_not_before"}
        early = liveview._gauge({**base, "last_ms": 14.0, "margin_ms": 186.0})
        late = liveview._gauge({**base, "last_ms": 345.0, "margin_ms": -145.0})
        self.assertIn("TOO EARLY", early)
        self.assertNotIn("OVER LIMIT", late)
        self.assertNotIn("TOO EARLY", late)
