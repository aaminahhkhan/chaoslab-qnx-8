"""The native flight-recorder dump must be parsed strictly and audited fail-closed."""
import unittest

from limits import LIMITS_SHA256
import recorder_dump as rd

HZ = 1_000_000_000
EVENT_HEADER = "seq,cycles,mono_ns,type,tid,priority,peer,a,b"
TICK, HEARTBEAT, CONTROL, STOP = 1, 2, 3, 4


def header(**changes):
    values = dict(version=1, build_id="b1", source_commit="0123abc", limits_sha256=LIMITS_SHA256,
                  tier_profile="60/45/30/25/10", environment_sha256="e" * 64, seed=42,
                  scenario="freeze", cycles_per_sec=HZ, capacity=8192, design_rate_hz=600,
                  window_s=10, trigger_seq=0, frozen=1, lost_after_freeze=0, overwritten=0,
                  torn=0, gaps=0, count=0)
    values.update(changes)
    return values


def row(seq, t_ns, kind=TICK, a=0, b=0, cycles=None, mono=None):
    return dict(seq=seq, cycles=t_ns if cycles is None else cycles,
                mono_ns=t_ns if mono is None else mono, type=kind, tid=3, priority=60,
                peer=0, a=a, b=b)


def render(head, rows, extra=()):
    lines = [f"{k}={v}" for k, v in head.items()] + list(extra) + ["--events--", EVENT_HEADER]
    lines += [",".join(str(r[c]) for c in EVENT_HEADER.split(",")) for r in rows]
    return "\n".join(lines) + "\n"


def healthy(span_s=12, **head_changes):
    rows = [row(i + 1, 1_000_000_000 + i * 20_000_000) for i in range(span_s * 50)]
    last = rows[-1]
    rows[-1] = row(last["seq"], last["mono_ns"], STOP, a=1, b=last["mono_ns"] + 500)
    head = header(trigger_seq=rows[-1]["seq"], count=len(rows), **head_changes)
    return head, rows


def dump(head, rows, extra=()):
    return rd.parse_dump(render(head, rows, extra))


class ParserTests(unittest.TestCase):
    def test_parses_exact_header_and_rows(self):
        head, rows = healthy()
        parsed = dump(head, rows)
        self.assertEqual(parsed["header"]["limits_sha256"], LIMITS_SHA256)
        self.assertEqual(parsed["header"]["seed"], 42)
        self.assertEqual(len(parsed["events"]), len(rows))
        self.assertEqual(parsed["events"][-1]["type"], STOP)

    def test_rejects_duplicate_and_conflicting_header_keys(self):
        head, rows = healthy()
        with self.assertRaises(ValueError):
            dump(head, rows, extra=["limits_sha256=" + "0" * 64])

    def test_comment_and_quoted_lines_are_not_header_fields(self):
        head, rows = healthy()
        head.pop("seed")
        with self.assertRaises(ValueError):
            dump(head, rows, extra=["# seed=42", '"seed=42"'])

    def test_rejects_unknown_key_missing_key_and_bad_event_header(self):
        head, rows = healthy()
        with self.assertRaises(ValueError):
            dump(head, rows, extra=["surprise=1"])
        head.pop("torn")
        with self.assertRaises(ValueError):
            dump(head, rows)
        head, rows = healthy()
        text = render(head, rows).replace(EVENT_HEADER, "seq,cycles")
        with self.assertRaises(ValueError):
            rd.parse_dump(text)

    def test_rejects_malformed_event_rows(self):
        head, rows = healthy()
        text = render(head, rows) + "1,2,3\n"
        with self.assertRaises(ValueError):
            rd.parse_dump(text)


class AuditTests(unittest.TestCase):
    def verdict(self, head, rows, **kw):
        return rd.verify_dump(dump(head, rows), LIMITS_SHA256, **kw)

    def test_healthy_dump_passes_with_full_window(self):
        result = self.verdict(*healthy())
        self.assertEqual(result["verdict"], "PASS", result)
        self.assertFalse(result["partial"])
        self.assertGreaterEqual(result["span_ns"], 10_000_000_000)

    def test_limits_hash_mismatch_fails(self):
        head, rows = healthy(limits_sha256="0" * 64)
        self.assertEqual(self.verdict(head, rows)["verdict"], "FAIL")

    def test_unreported_sequence_gap_fails_and_reported_gap_is_surfaced(self):
        head, rows = healthy()
        del rows[100]
        head["count"] = len(rows)
        self.assertEqual(self.verdict(head, rows)["verdict"], "FAIL")
        head["gaps"] = 1
        result = self.verdict(head, rows)
        self.assertEqual(result["gaps"], 1)
        self.assertNotEqual(result["verdict"], "PASS")   # a lossy window is never a clean pass

    def test_torn_slot_makes_window_inconclusive(self):
        head, rows = healthy(torn=1)
        self.assertEqual(self.verdict(head, rows)["verdict"], "INCONCLUSIVE")

    def test_stop_without_cycle_clock_is_inconclusive(self):
        head, rows = healthy()
        rows[-1]["cycles"] = 0
        self.assertEqual(self.verdict(head, rows)["verdict"], "INCONCLUSIVE")

    def test_short_window_is_partial_and_not_a_pass(self):
        result = self.verdict(*healthy(span_s=4))
        self.assertTrue(result["partial"])
        self.assertEqual(result["verdict"], "INCONCLUSIVE")

    def test_last_event_must_be_the_trigger_stop(self):
        head, rows = healthy()
        rows.append(row(rows[-1]["seq"] + 1, rows[-1]["mono_ns"] + 1_000_000))
        head["count"] = len(rows)
        self.assertEqual(self.verdict(head, rows)["verdict"], "FAIL")

    def test_undersized_ring_fails(self):
        head, rows = healthy(capacity=512)
        self.assertEqual(self.verdict(head, rows)["verdict"], "FAIL")

    def test_header_count_must_match_rows(self):
        head, rows = healthy()
        head["count"] += 1
        self.assertEqual(self.verdict(head, rows)["verdict"], "FAIL")

    def test_dual_clock_disagreement_fails(self):
        head, rows = healthy()
        for r in rows[100:]:
            r["cycles"] += 50_000_000     # 50 ms jump in the cycle clock only
        self.assertEqual(self.verdict(head, rows)["verdict"], "FAIL")

    def test_clock_regression_fails(self):
        head, rows = healthy()
        rows[200]["mono_ns"] -= 500_000_000
        rows[200]["cycles"] -= 500_000_000
        self.assertEqual(self.verdict(head, rows)["verdict"], "FAIL")

    def test_fault_to_stop_latency_uses_both_clocks(self):
        head, rows = healthy()
        stop = rows[-1]["mono_ns"]
        fault = dict(hz=HZ, before=(stop - 30_000_000, stop - 30_000_000, stop - 29_999_000),
                     after=(stop - 29_990_000, stop - 29_990_000, stop - 29_989_000))
        result = self.verdict(head, rows, fault_clock=fault)
        self.assertEqual(result["verdict"], "PASS", result)
        lo, hi = result["latency"]["mono_ns"]
        self.assertTrue(29_000_000 < lo <= hi < 31_000_000)
        self.assertEqual(len(result["latency"]["cycle_ns"]), 2)

    def test_fault_clock_frequency_mismatch_fails(self):
        head, rows = healthy()
        stop = rows[-1]["mono_ns"]
        fault = dict(hz=HZ + 1, before=(1, 1, 2), after=(3, 3, 4))
        self.assertEqual(self.verdict(head, rows, fault_clock=fault)["verdict"], "FAIL")


class ManualDumpTests(unittest.TestCase):
    def manual(self, span_s=2, **changes):
        rows = [row(i + 1, 1_000_000_000 + i * 20_000_000) for i in range(span_s * 50)]
        head = header(frozen=0, trigger_seq=0, count=len(rows), **changes)
        return head, rows

    def test_manual_dump_is_audited_for_structure_without_trigger_rules(self):
        result = rd.verify_dump(dump(*self.manual()), LIMITS_SHA256)
        self.assertEqual(result["kind"], "manual")
        self.assertEqual(result["verdict"], "PASS", result)

    def test_manual_dump_still_fails_on_unreported_gap_or_wrong_limits(self):
        head, rows = self.manual()
        del rows[10]
        head["count"] = len(rows)
        self.assertEqual(rd.verify_dump(dump(head, rows), LIMITS_SHA256)["verdict"], "FAIL")
        head, rows = self.manual(limits_sha256="0" * 64)
        self.assertEqual(rd.verify_dump(dump(head, rows), LIMITS_SHA256)["verdict"], "FAIL")

    def test_triggered_dump_is_never_mistaken_for_manual(self):
        head, rows = healthy()
        self.assertEqual(rd.verify_dump(dump(head, rows), LIMITS_SHA256)["kind"], "trigger")


class TraceAndReplayTests(unittest.TestCase):
    def test_trace_dump_is_the_final_fifty_events_ending_at_the_trigger(self):
        parsed = dump(*healthy())
        recent = rd.trace_dump(parsed)
        self.assertEqual(len(recent), 50)
        self.assertEqual(recent[-1]["type"], STOP)
        self.assertEqual([r["seq"] for r in recent], list(range(parsed["events"][-1]["seq"] - 49,
                                                                parsed["events"][-1]["seq"] + 1)))

    def test_replay_plan_keeps_seed_and_orders_key_events_only(self):
        head, rows = healthy()
        rows[10] = row(rows[10]["seq"], rows[10]["mono_ns"], CONTROL, a=0x5110, b=0)
        plan = rd.replay_plan(dump(head, rows))
        self.assertEqual((plan["seed"], plan["scenario"], plan["source_commit"]), (42, "freeze", "0123abc"))
        self.assertEqual(plan["key_events"], ["CONTROL:20752:0", "STOP:1"])
        self.assertEqual(plan["timeline"][0]["t_ms"], 0.0)

    def test_replay_matches_on_order_not_on_timestamps(self):
        head, rows = healthy()
        a = rd.replay_plan(dump(head, rows))
        shifted = [dict(r, mono_ns=r["mono_ns"] + 7_000_000, cycles=r["cycles"] + 7_000_000) for r in rows]
        b = rd.replay_plan(dump(head, shifted))
        self.assertTrue(rd.compare_replay(a, b)["match"])

    def test_replay_mismatch_on_cause_seed_or_order(self):
        head, rows = healthy()
        base = rd.replay_plan(dump(head, rows))
        other = dict(base, key_events=["STOP:2"])
        self.assertFalse(rd.compare_replay(base, other)["match"])
        self.assertFalse(rd.compare_replay(base, dict(base, seed=43))["match"])
        self.assertFalse(rd.compare_replay(base, dict(base, key_events=list(reversed(base["key_events"])) + ["X"]))["match"])

    def test_two_empty_key_event_lists_are_not_a_match(self):
        head, rows = healthy()
        base = rd.replay_plan(dump(head, rows))
        empty = dict(base, key_events=[])
        result = rd.compare_replay(empty, dict(empty))
        self.assertFalse(result["match"])
        self.assertIn("no key events to compare", result["reasons"])
        self.assertTrue(rd.compare_replay(base, dict(base))["match"])      # non-empty equal lists still match
        self.assertFalse(rd.compare_replay(base, empty)["match"])

    def test_replay_requires_a_seed(self):
        head, rows = healthy()
        parsed = dump(head, rows)
        parsed["header"]["seed"] = None
        with self.assertRaises(ValueError):
            rd.replay_plan(parsed)


class ReplayCliTests(unittest.TestCase):
    def files(self, tmp, second_rows=None, second_head=None):
        from pathlib import Path
        head, rows = healthy()
        a = Path(tmp) / "a.txt"
        a.write_text(render(head, rows))
        b = Path(tmp) / "b.txt"
        b.write_text(render(second_head or head, second_rows or rows))
        return a, b

    def test_replay_cli_matches_same_seed_rerun_and_writes_timeline(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            a, b = self.files(tmp)
            out = Path(tmp) / "timeline.json"
            self.assertEqual(rd.main(["replay", str(a), str(b), "--out", str(out)]), 0)
            result = json.loads(out.read_text())
            self.assertTrue(result["comparison"]["match"])
            self.assertEqual(result["original"]["seed"], 42)
            self.assertEqual(result["original"]["timeline"][0]["t_ms"], 0.0)

    def test_replay_cli_fails_on_different_key_events(self):
        import tempfile
        head, rows = healthy()
        rows = [dict(r) for r in rows]
        rows[-1]["a"] = 2
        with tempfile.TemporaryDirectory() as tmp:
            a, b = self.files(tmp, second_rows=rows)
            self.assertEqual(rd.main(["replay", str(a), str(b)]), 1)


if __name__ == "__main__":
    unittest.main()
