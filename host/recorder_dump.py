"""Strict parser, fail-closed audit and replay plan for native flight-recorder dumps."""

import argparse
import json
import re
import sys
from fractions import Fraction
from pathlib import Path

from dual_clock import ClockStamp, latency_bounds
from limits import LIMITS_SHA256, R1_MS

EVENT_COLUMNS = ["seq", "cycles", "mono_ns", "type", "tid", "priority", "peer", "a", "b"]
TYPE_NAMES = {1: "TICK", 2: "HEARTBEAT", 3: "CONTROL", 4: "STOP", 5: "REJECT"}
STOP_TYPE = 4
INT_KEYS = ["version", "seed", "cycles_per_sec", "capacity", "design_rate_hz", "window_s",
            "trigger_seq", "frozen", "lost_after_freeze", "overwritten", "torn", "gaps", "count"]
STR_KEYS = ["build_id", "source_commit", "limits_sha256", "tier_profile", "environment_sha256", "scenario"]
HEADER_KEYS = set(INT_KEYS) | set(STR_KEYS)
WINDOW_NS = 10_000_000_000
MIN_CAPACITY = 1000
PAIR_TOLERANCE_NS = 1_000_000      # fixed before any measurement: two clock reads plus preemption
PAIR_TOLERANCE_PPM = 1000
_KEY_VALUE = re.compile(r"^([a-z0-9_]+)=(\S*)$")


def parse_dump(text):
    lines = text.splitlines()
    if "--events--" not in lines:
        raise ValueError("Missing --events-- separator")
    split = lines.index("--events--")
    header = {}
    for number, line in enumerate(lines[:split], 1):
        if not line or line.startswith("#"):
            continue
        match = _KEY_VALUE.match(line)
        if not match:
            raise ValueError(f"Malformed header line {number}")
        key, value = match.groups()
        if key not in HEADER_KEYS:
            raise ValueError(f"Unknown header key {key}")
        if key in header:
            raise ValueError(f"Duplicate header key {key}")
        header[key] = int(value) if key in INT_KEYS else value
        if key in INT_KEYS and not re.fullmatch(r"-?\d+", value):
            raise ValueError(f"Header key {key} is not an integer")
    missing = HEADER_KEYS - set(header)
    if missing:
        raise ValueError(f"Missing header keys {sorted(missing)}")
    body = lines[split + 1:]
    if not body or body[0] != ",".join(EVENT_COLUMNS):
        raise ValueError("Unexpected event header")
    events = []
    for number, line in enumerate(body[1:], split + 3):
        fields = line.split(",")
        if len(fields) != len(EVENT_COLUMNS) or not all(re.fullmatch(r"-?\d+", f) for f in fields):
            raise ValueError(f"Malformed event row {number}")
        events.append(dict(zip(EVENT_COLUMNS, map(int, fields))))
    return {"header": header, "events": events}


def _gap_count(events):
    return sum(max(0, b["seq"] - a["seq"] - 1) for a, b in zip(events, events[1:]))


def verify_dump(dump, limits_sha256=LIMITS_SHA256, fault_clock=None):
    head, events = dump["header"], dump["events"]
    fail, inconclusive = [], []
    manual = not head["frozen"] and head["trigger_seq"] == 0
    if head["limits_sha256"] != limits_sha256:
        fail.append("limits hash differs from the frozen specification")
    if head["capacity"] < max(MIN_CAPACITY, head["window_s"] * head["design_rate_hz"]) or head["window_s"] < 10:
        fail.append("ring is smaller than its time window at the design rate")
    if head["count"] != len(events):
        fail.append("header count does not match the event rows")
    span = gaps = 0
    latency = None
    dual = {"pairs": 0, "max_error_ns": 0}
    if not events:
        fail.append("dump holds no events")
    else:
        seqs = [e["seq"] for e in events]
        if any(b <= a for a, b in zip(seqs, seqs[1:])):
            fail.append("sequence numbers are not strictly increasing")
        gaps = _gap_count(events)
        if gaps != head["gaps"]:
            fail.append(f"unreported sequence gaps: rows show {gaps}, header says {head['gaps']}")
        last = events[-1]
        if manual:
            pass
        elif last["type"] != STOP_TYPE or last["seq"] != head["trigger_seq"] or not head["frozen"]:
            fail.append("final event is not the frozen trigger STOP")
        if not head["torn"] and not head["gaps"] and events[0]["seq"] != head["overwritten"] + 1:
            fail.append("window does not start at the oldest surviving sequence number")
        span = last["mono_ns"] - events[0]["mono_ns"]
        cps = head["cycles_per_sec"]
        for a, b in zip(events, events[1:]):
            if b["mono_ns"] < a["mono_ns"] or (a["cycles"] and b["cycles"] and b["cycles"] < a["cycles"]):
                fail.append(f"clock regression at seq {b['seq']}")
                break
            if cps > 0 and a["cycles"] and b["cycles"] and a["mono_ns"] and b["mono_ns"]:
                delta = b["mono_ns"] - a["mono_ns"]
                error = abs(float(Fraction((b["cycles"] - a["cycles"]) * 1_000_000_000, cps)) - delta)
                dual["pairs"] += 1
                dual["max_error_ns"] = max(dual["max_error_ns"], error)
                if error > PAIR_TOLERANCE_NS + delta * PAIR_TOLERANCE_PPM / 1_000_000:
                    fail.append(f"cycle and monotonic clocks disagree by {error:.0f} ns at seq {b['seq']}")
                    break
        if any(e["type"] == STOP_TYPE and (not e["cycles"] or not e["mono_ns"]) for e in events):
            inconclusive.append("a STOP event lacks one of its two clocks")
        if fault_clock is not None and not fail and not manual:
            latency, problem = _latency(fault_clock, last, cps)
            if problem:
                fail.append(problem)
            elif latency["r1"] == "FAIL":
                fail.append("fault-to-STOP latency exceeds R1")
            elif latency["r1"] == "INCONCLUSIVE":
                inconclusive.append("fault-to-STOP latency interval straddles R1")
    if head["torn"]:
        inconclusive.append(f"{head['torn']} slot(s) were torn and excluded")
    if head["gaps"]:
        inconclusive.append(f"{head['gaps']} sequence number(s) missing inside the window")
    partial = span < WINDOW_NS
    if partial and events and not manual:
        inconclusive.append("recording shorter than the 10 s window (partial)")
    verdict = "FAIL" if fail else "INCONCLUSIVE" if inconclusive else "PASS"
    return {"verdict": verdict, "kind": "manual" if manual else "trigger",
            "reasons": fail + inconclusive, "partial": partial, "span_ns": span,
            "gaps": gaps, "torn": head["torn"], "lost_after_freeze": head["lost_after_freeze"],
            "overwritten": head["overwritten"], "dual_clock": dual, "latency": latency}


def _latency(fault, stop_event, cps):
    if fault["hz"] != cps:
        return None, "fault clock frequency differs from the recorder"
    try:
        bounds = latency_bounds(ClockStamp(*fault["before"]), ClockStamp(*fault["after"]),
                                ClockStamp(stop_event["mono_ns"], stop_event["cycles"], stop_event["b"]), cps)
    except ValueError as error:
        return None, f"fault and STOP clock samples are inconsistent: {error}"
    limit = R1_MS * 1_000_000
    lo, hi = bounds["mono_ns"]
    bounds["r1"] = "PASS" if hi <= limit else "FAIL" if lo > limit else "INCONCLUSIVE"
    return bounds, None


def trace_dump(dump, count=50):
    return dump["events"][-count:]


def _key(event):
    name = TYPE_NAMES.get(event["type"], str(event["type"]))
    if name == "STOP":
        return f"STOP:{event['a']}"
    if name in ("CONTROL", "REJECT"):
        return f"{name}:{event['a']}:{event['b']}"
    return None


def replay_plan(dump):
    head, events = dump["header"], dump["events"]
    if head.get("seed") is None or not events:
        raise ValueError("A replay needs a seed and a non-empty dump")
    origin = events[0]["mono_ns"]
    return {"seed": head["seed"], "scenario": head["scenario"], "source_commit": head["source_commit"],
            "limits_sha256": head["limits_sha256"],
            "timeline": [{"seq": e["seq"], "t_ms": round((e["mono_ns"] - origin) / 1e6, 3),
                          "type": TYPE_NAMES.get(e["type"], str(e["type"])), "a": e["a"], "b": e["b"],
                          "peer": e["peer"], "priority": e["priority"]} for e in events],
            "key_events": [k for k in map(_key, events) if k]}


def compare_replay(original, rerun):
    reasons = [f"{name} differs" for name in ("seed", "scenario", "limits_sha256")
               if original.get(name) != rerun.get(name)]
    if not original.get("key_events") and not rerun.get("key_events"):
        reasons.append("no key events to compare")  # two empty lists agree on nothing
    elif original.get("key_events") != rerun.get("key_events"):
        reasons.append("key event order differs")
    return {"match": not reasons, "reasons": reasons}


def read_fault_log(path):
    text = Path(path).read_text()
    found = re.findall(r"^FAULT_CLOCK hz=(\d+) before=(\d+),(\d+),(\d+) after=(\d+),(\d+),(\d+)$", text, re.M)
    errors = re.findall(r"^FIXTURE_ERROR (\S+)$", text, re.M)
    observed = re.findall(r"^OBSERVED mode=SAFE_ESTOP cause=(\d+) ", text, re.M)
    if errors or len(found) != 1 or len(observed) != 1:
        raise ValueError(f"Fault log is not a single complete fault ({errors or 'count'})")
    hz, b1, c1, a1, b2, c2, a2 = map(int, found[0])
    return {"hz": hz, "before": (b1, c1, a1), "after": (b2, c2, a2), "cause": int(observed[0])}


def _replay_command(args):
    try:
        plans = [replay_plan(parse_dump(path.read_text())) for path in (args.original, args.rerun)]
        comparison = compare_replay(*plans)
    except (ValueError, OSError) as error:
        print("replay FAIL", error)
        return 1
    if args.out:
        args.out.write_text(json.dumps({"original": plans[0], "rerun": plans[1], "comparison": comparison,
                                        "note": "order and cause only; timestamps are never compared"},
                                       indent=2) + "\n")
    print("replay", "MATCH" if comparison["match"] else "MISMATCH", comparison["reasons"])
    return 0 if comparison["match"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("dump", type=Path)
    verify.add_argument("--fault-log", type=Path)
    verify.add_argument("--out", type=Path)
    replay = sub.add_parser("replay")
    replay.add_argument("original", type=Path)
    replay.add_argument("rerun", type=Path)
    replay.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.command == "replay":
        return _replay_command(args)
    try:
        dump = parse_dump(args.dump.read_text())
        fault = read_fault_log(args.fault_log) if args.fault_log else None
        result = verify_dump(dump, LIMITS_SHA256, fault)
        if fault and dump["events"] and fault["cause"] != dump["events"][-1]["a"]:
            result = dict(result, verdict="FAIL",
                          reasons=result["reasons"] + ["fixture cause differs from the recorded STOP cause"])
    except (ValueError, OSError) as error:
        result = {"verdict": "FAIL", "reasons": [f"unreadable dump: {error}"]}
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        args.out.write_text(text + "\n")
    print(args.dump.name, result["verdict"], result["reasons"])
    return 0 if result["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
