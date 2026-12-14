"""Turn one trial's raw guest evidence into a verdict per rule, as the rules file declares.

Adapter formats: 'recorder_csv' (the target's own dual-clock event recorder, needs the injector's FAULT_CLOCK and the
recorder CSV) and 'line' (CHAOSLAB_PROBE lines from chaoslab_probe.h, or the watcher's observation). Every verdict is
fail-closed: anything missing or malformed is INCONCLUSIVE (or FAIL when the rule says so), never PASS."""
import probe
from matrix import evaluate
from supervised_evidence import stop_bounds


def _classify_motor(clocks, limit_ms):
    stop = clocks["motor"][0]
    return probe.classify(min(stop["mono_ns"][0], stop["cycle_ns"][0]), max(stop["mono_ns"][1], stop["cycle_ns"][1]),
                          limit_ms)


def _latch(clocks, limit_ms):
    latch = clocks["actuator"]
    lo = min(latch["mono_ns"][0], latch["cycle_ns"][0])
    hi = max(clocks["actuator_observation_upper_ns"], latch["cycle_ns"][1])
    return probe.classify(lo, hi, limit_ms)


def initial_verdicts(target, fault_id, copies):
    """Before any evidence is read every rule that applies is INCONCLUSIVE, so a crashed trial can never pass."""
    return {r["id"]: ("INCONCLUSIVE" if fault_id in r["faults"] and (copies or not r["when_loaded"]) else "N/A")
            for r in target.rules}


def evaluate_trial(target, fault_id, copies, terminal, evidence):
    """Return (fields, verdicts, clocks). fields are extra ledger columns; verdicts maps rule id to a verdict."""
    rules = [r for r in target.rules if fault_id in r["faults"]]
    verdicts = initial_verdicts(target, fault_id, copies)
    if target.adapter["format"] == "line":
        return _line(target, rules, verdicts, terminal, evidence)
    return _recorder(target, rules, verdicts, copies, terminal, evidence)


def _recorder(target, rules, verdicts, copies, terminal, raw):
    stop = next((r for r in rules if r["kind"] == "stop_within"), None)
    tick = next((r for r in rules if r["kind"] == "late_tick_within"), None)
    result = evaluate(raw, terminal, copies, r1_ms=stop["limit_ms"] if stop else None,
                      r2_ns=round(tick["limit_ms"] * 1e6) if tick else None)
    clocks = stop_bounds(raw, terminal)
    measure = {k: v for k, v in result.items() if k not in ("R1", "R2")}
    for rule in rules:
        if rule["kind"] == "stop_within":
            verdicts[rule["id"]] = _classify_motor(clocks, rule["limit_ms"])
            if result["R1"] not in ("PASS", "FAIL") or result["error"]:
                verdicts[rule["id"]] = "INCONCLUSIVE"
        elif rule["kind"] == "late_tick_within" and (copies or not rule["when_loaded"]):
            verdicts[rule["id"]] = result["R2"]
        elif rule["kind"] == "latch_stop_within":
            verdicts[rule["id"]] = _latch(clocks, rule["limit_ms"])
    measure["actuator_cause"] = clocks["actuator_cause"]
    measure["actuator_upper_ms"] = clocks["actuator_observation_upper_ns"] / 1e6
    return measure, verdicts, clocks


def _line(target, rules, verdicts, terminal, probe_text):
    fields, reasons = {"adapter_level": target.adapter_level}, []
    clocks = None
    for rule in rules:
        if rule["kind"] == "stop_within":
            out = probe.stop_within(terminal, probe_text, rule["limit_ms"], rule["verdict_on_missing"],
                                    extra_ns=round(target.adapter.get("poll_us", 0) * 1000))
            for key in ("stop_latency_ms", "t0_ns", "t_stop_ns", "prefault_stops"):
                if key in out:
                    fields[key] = out[key]
            clocks = out.get("bounds", clocks)
        elif rule["kind"] == "stop_not_before":
            out = probe.stop_not_before(terminal, probe_text, rule["limit_ms"], rule["verdict_on_missing"])
            for key in ("stop_latency_ms", "t0_ns", "t_stop_ns", "prefault_stops"):
                if key in out and key not in fields:
                    fields[key] = out[key]
        elif rule["kind"] == "no_false_stop":
            out = probe.no_false_stop(terminal, probe_text, rule["verdict_on_missing"])
            fields["prefault_stops"] = out.get("prefault_stops", fields.get("prefault_stops"))
        else:
            continue
        verdicts[rule["id"]] = out["verdict"]
        if out["reason"]:
            reasons.append(f"{rule['id']}: {out['reason']}")
    if reasons:
        fields["error"] = "; ".join(reasons)
    return fields, verdicts, clocks
