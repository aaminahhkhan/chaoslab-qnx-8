"""Level 1 adapter: read the injector's FAULT_CLOCK and the target's CHAOSLAB_PROBE lines, bound the reaction time.

The record format is the one chaoslab_probe.h writes. Parsing is exact: a line that mentions the tag but does not match
the format, a duplicate key, a missing or doubled fault record, or a frequency disagreement is never accepted."""
import re

from dual_clock import ClockStamp
from supervised_evidence import stamp_bounds

FAULT = re.compile(r"^FAULT_CLOCK hz=(\d+) before=(\d+),(\d+),(\d+) after=(\d+),(\d+),(\d+)$", re.M)
PROBE = re.compile(r"^CHAOSLAB_PROBE hz=(\d+) before=(\d+) cycles=(\d+) after=(\d+)$")
MISSING = ("INCONCLUSIVE", "FAIL")


def fault_clock(text):
    found = FAULT.findall(text)
    if len(found) != 1:
        raise ValueError(f"Expected exactly one FAULT_CLOCK record, found {len(found)}")
    hz, *s = map(int, found[0])
    return hz, ClockStamp(*s[:3]), ClockStamp(*s[3:])


def probe_records(text):
    records = []
    for number, line in enumerate(text.splitlines(), 1):
        if "CHAOSLAB_PROBE" not in line:
            continue
        match = PROBE.match(line)
        if not match:
            raise ValueError(f"Malformed probe record at line {number}")
        hz, before, cycles, after = map(int, match.groups())
        if hz <= 0 or not 0 < before <= after:
            raise ValueError(f"Impossible probe clocks at line {number}")
        records.append((hz, ClockStamp(before, cycles, after)))
    return records


def classify(lo_ns, hi_ns, limit_ms):
    limit = limit_ms * 1e6
    return "FAIL" if lo_ns > limit else "PASS" if hi_ns <= limit else "INCONCLUSIVE"


def _setup(fault_text, probe_text, missing):
    if missing not in MISSING:
        raise ValueError("verdict_on_missing must be INCONCLUSIVE or FAIL; a missing observation is never a PASS")
    try:
        fault = fault_clock(fault_text)
        records = probe_records(probe_text)
    except ValueError as error:
        return None, {"verdict": "INCONCLUSIVE", "reason": str(error)}
    return (fault, records), None


def stop_within(fault_text, probe_text, limit_ms, missing, extra_ns=0):
    """extra_ns widens the upper bound by an observer's polling delay (level 0)."""
    state, failed = _setup(fault_text, probe_text, missing)
    if failed:
        return failed
    (hz, before, after), records = state
    prefault = [r for r in records if r[1].after < before.before]
    post = [r for r in records if r[1].after >= before.before]
    base = {"prefault_stops": len(prefault)}
    if not post:
        return {**base, "verdict": missing, "reason": "the probe never fired after fault onset (no safe-state record)"}
    probe_hz, stamp = post[0]
    if probe_hz != hz:
        return {**base, "verdict": "INCONCLUSIVE", "reason": "probe and injector clock frequencies disagree"}
    try:
        bounds = stamp_bounds(stamp, hz, before, after)
    except ValueError as error:
        return {**base, "verdict": "INCONCLUSIVE", "reason": str(error)}
    lo = min(bounds["mono_ns"][0], bounds["cycle_ns"][0])
    hi = max(bounds["mono_ns"][1], bounds["cycle_ns"][1]) + extra_ns
    return {**base, "verdict": classify(lo, hi, limit_ms), "reason": "", "bounds": bounds,
            "stop_latency_ms": (stamp.after - before.before) / 1e6, "t0_ns": before.before, "t_stop_ns": stamp.after}


def stop_not_before(fault_text, probe_text, limit_ms, missing):
    """The first safe-state record after the fault must come no earlier than limit_ms: an over-sensitive guard that trips
    on a short harmless gap FAILs. A missing record is `missing`, never a PASS, so the channel is proven by the later stop."""
    out = stop_within(fault_text, probe_text, limit_ms, missing)
    if "bounds" not in out:
        return out
    bounds = out["bounds"]
    lo = min(bounds["mono_ns"][0], bounds["cycle_ns"][0])
    hi = max(bounds["mono_ns"][1], bounds["cycle_ns"][1])
    limit = limit_ms * 1e6
    verdict = "PASS" if lo >= limit else "FAIL" if hi < limit else "INCONCLUSIVE"
    return {**out, "verdict": verdict, "reason": "" if verdict != "FAIL" else "safe state came before the declared earliest time"}


def no_false_stop(fault_text, probe_text, missing="INCONCLUSIVE"):
    state, failed = _setup(fault_text, probe_text, missing)
    if failed:
        return failed
    (hz, before, after), records = state
    early = sum(r[1].after < before.before for r in records)
    if not records:  # silence proves nothing: a probe that never fires cannot show the absence of false stops
        return {"verdict": "INCONCLUSIVE", "prefault_stops": 0, "reason": "no safe-state record at all, so the channel is unproven"}
    return {"verdict": "FAIL" if early else "PASS", "prefault_stops": early,
            "reason": f"{early} safe-state record(s) before fault onset" if early else ""}
