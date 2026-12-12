"""Reconcile the frozen D7 ledger to guest archives and export one row per stop."""
import argparse
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile

from limits import LIMITS_SHA256, R1_MS
from d1_cross_cpu import ALLOWANCE_NS
from matrix import LOADS, evaluate, scenarios
from supervised_evidence import stop_bounds


def match_plan(cases, rows):
    expected = [(build, i, *case) for build in ("motor_buggy", "motor_fixed")
                for i, case in enumerate(cases)]
    actual = [(r["build"], r["scenario_id"], r["fault"], r["load"], r["jitter_us"]) for r in rows]
    if actual != expected:
        raise ValueError("Attempt identities, order or count differ from the prospective schedule")


def read_json(path):
    return json.loads(path.read_bytes())


def raw_stops(raw, terminal, build, index, digest):
    """Include pre-fault events as signed offsets, even in an inconclusive trial."""
    fault = re.findall(r"^FAULT_CLOCK hz=(\d+) before=(\d+),(\d+),(\d+) after=(\d+),(\d+),(\d+)$",
                       terminal, re.M)
    if len(fault) != 1:
        raise ValueError("Expected one complete fault bracket")
    hz, start, c1, start_hi, end_lo, c2, end = map(int, fault[0])
    if not (0 < hz and 0 < start <= start_hi <= end_lo <= end and 0 < c1 <= c2):
        raise ValueError("Invalid fault clock bracket")
    records = {}
    for row in csv.DictReader(io.StringIO(raw)):
        name = row["event"]
        if name not in {"STOP", "STOP_CYCLES", "STOP_MONO_BEFORE"}:
            continue
        group = records.setdefault(int(row["t_ns"]), {})
        if name in group:
            raise ValueError("Duplicate stop record")
        group[name] = int(row["b"])
    stamps = []
    for after, values in sorted(records.items()):
        if set(values) != {"STOP", "STOP_CYCLES", "STOP_MONO_BEFORE"}:
            raise ValueError("Incomplete raw motor STOP")
        stamps.append(("STOP", "motor stale", values["STOP_MONO_BEFORE"], values["STOP_CYCLES"], after, None))
    act = re.findall(r"^ACTUATOR owner=(\d+) count=(\d+) cause=(\d+) hz=(\d+) before=(\d+) cycles=(\d+) after=(\d+) observed=(\d+)$",
                     terminal, re.M)
    if len(act) != 1:
        raise ValueError("Expected one actuator latch")
    owner, count, cause, frequency, lo, cycle, hi, observed = map(int, act[0])
    if count != 1 or frequency != hz or hi > observed:
        raise ValueError("Incomplete actuator-clock record")
    stamps.append(("SAFE_ESTOP", cause, lo, cycle, hi, observed))
    for label, cause, lo, cycle, hi, observed in stamps:
        if not (0 < lo <= hi and cycle > 0):
            raise ValueError("Invalid stop timestamp")
        cycle_lo = (cycle-c2)*1e9/hz
        cycle_hi = (cycle-c1)*1e9/hz
        if max(abs(cycle_lo-(hi-start)), abs(cycle_hi-(lo-end))) > ALLOWANCE_NS:
            raise ValueError("Raw stop record exceeds D1 clock disagreement allowance")
        relation = "before_fault" if hi < start else "after_fault" if lo >= end else "overlap"
        yield dict(build=build, scenario_id=index, event=label, relation=relation, cause=cause,
                   cycles_per_sec=hz, fault_before_lo_ns=start, fault_before_cycles=c1, fault_before_hi_ns=start_hi,
                   fault_after_lo_ns=end_lo, fault_after_cycles=c2, fault_after_hi_ns=end,
                   stop_mono_before_ns=lo, stop_cycles=cycle, stop_mono_after_ns=hi,
                   mono_lower_ns=lo-end, mono_upper_ns=hi-start, cycle_lower_ns=cycle_lo, cycle_upper_ns=cycle_hi,
                   observed_upper_ns=observed-start if observed is not None else "",
                   source_sha256=digest, limits_sha256=LIMITS_SHA256)


def audit(run, output):
    plan = read_json(run / "predeclared.json")
    env = read_json(run / "environment.json")
    if (plan["limits_sha256"] != LIMITS_SHA256 or env["limits_sha256"] != LIMITS_SHA256
            or plan["cases"] != [list(c) for c in scenarios(200, 42)]
            or plan["attempts_per_case"] != 1 or not env["accelerator"]["enabled"]
            or env["accelerator"]["vcpus"] != 2 or env["source"]["kind"] != "git archive"):
        raise ValueError("Campaign provenance or scenario schedule mismatch")
    for program, build in read_json(run / "deployed.json").items():
        if hashlib.sha256((run / program).read_bytes()).hexdigest() != build["sha256"]:
            raise ValueError(f"Binary identity mismatch for {program}")
    rows = [json.loads(line) for line in (run / "results.jsonl").read_text().splitlines()]
    match_plan(plan["cases"], rows)
    if len({r["guest_trial_dir"] for r in rows}) != len(rows):
        raise ValueError("Guest directory reused")
    output.mkdir(exist_ok=False)
    errors, hashes, faults, issues = [], set(), set(), []
    stop_rows = []
    rescored = []
    archives = 0
    totals = {}
    for build in plan["builds"]:
        totals[build] = {key: Counter() for key in ("R1", "R2", "actuator_R1", "actuator_cause")}
    for row in rows:
        build, idx = row["build"], row["scenario_id"]
        case = run / "trials" / build / f"{idx:03d}"
        for key in totals[build]:
            totals[build][key][str(row.get(key, "unavailable"))] += 1
        if row.get("error") or row["R2"] == "FAIL" or row["actuator_R1"] != "PASS" or row.get("actuator_cause") != 2:
            issues.append({k: row.get(k) for k in ("build", "scenario_id", "fault", "load", "R1", "R2",
                                                     "max_tick_late_ms", "actuator_R1", "actuator_cause", "error")})
        try:
            if row["limits_sha256"] != LIMITS_SHA256:
                raise ValueError("Trial uses different limits")
            with tarfile.open(case / "guest.tar") as archive:
                archives += 1
                folder = Path(row["guest_trial_dir"]).name
                names = archive.getnames()
                if len(names) != len(set(names)) or not all(n.split("/")[0] == folder for n in names):
                    raise ValueError("Unexpected guest archive member or duplicate name")
                def member(name):
                    return archive.extractfile(f"{folder}/{name}").read()
                data = member("motor.csv")
                terminal = (case / "terminal.log").read_text()
                for name in ("fault.log", "motor.log", "actuator.log", "supervisor.log", "lease.log"):
                    text = member(name).decode().strip()
                    if not text or text not in terminal:
                        raise ValueError(f"Archive/terminal mismatch in {name}")
                priority, copies = LOADS[row["load"]]
                for worker in range(1, copies + 1):
                    hog = member(f"hog-{worker}.log").decode().strip()
                    if hog not in terminal or f"hog_ms scheduling: FIFO priority={priority}" not in hog.splitlines():
                        raise ValueError("Load worker scheduling evidence mismatch")
                if member("lease.log").decode().splitlines().count("INJECTOR_ARMED") != 1:
                    raise ValueError("Missing unique arming event")
            digest = hashlib.sha256(data).hexdigest()
            if digest in hashes or data != (case / "motor.csv").read_bytes():
                raise ValueError("Duplicate or inconsistent motor evidence")
            hashes.add(digest)
            raw = data.decode()
            stop_rows.extend(list(raw_stops(raw, terminal, build, idx, digest)))
            result = evaluate(raw, terminal, LOADS[row["load"]][1])
            if result["t0_ns"] in faults or f"fault {row['fault']} applied to pid " not in terminal:
                raise ValueError("Fault identity mismatch")
            faults.add(result["t0_ns"])
            observed = stop_bounds(raw, terminal)
            if row.get("error"):
                if row["error"] != "Fault and STOP samples overlap or regress" or not observed.get("prefault_motor"):
                    raise ValueError("Retained runner disposition: " + row["error"])
            else:
                for key in ("R2", "stop_latency_ms", "worst_tick_wake_ns", "worst_tick_deadline_ns"):
                    if row.get(key) != result[key]:
                        raise ValueError(f"Ledger disagrees with {key}")
                if observed != read_json(case / "clocks.json"):
                    raise ValueError("Clock evidence differs from archived result")
            qualification = dict(build=build, scenario_id=idx, original_R1=row["R1"], original_R2=row["R2"],
                                 original_actuator_R1=row["actuator_R1"], original_error=row.get("error"),
                                 R2=result["R2"], max_tick_late_ms=result["max_tick_late_ms"],
                                 motor_latency_ms=result["stop_latency_ms"], prefault_stops=result["prefault_stops"],
                                 actuator_cause=observed["actuator_cause"],
                                 actuator_upper_ms=observed["actuator_observation_upper_ns"]/1e6)
            limit = R1_MS * 1_000_000
            for name, evidence in (("R1", observed["motor"][0]), ("actuator_R1", observed["actuator"])):
                lower = min(evidence["mono_ns"][0], evidence["cycle_ns"][0])
                upper = max(evidence["mono_ns"][1], evidence["cycle_ns"][1])
                if name == "actuator_R1":
                    upper = max(upper, observed["actuator_observation_upper_ns"])
                expected = "FAIL" if lower > limit else "PASS" if upper <= limit else "INCONCLUSIVE"
                if name == "R1" and (result["error"] or result["R1"] not in ("PASS", "FAIL")):
                    expected = "INCONCLUSIVE"
                qualification[name] = expected
                if not row.get("error") and row[name] != expected:
                    raise ValueError(f"Clock bounds disagree with {name}")
            rescored.append(qualification)
        except (ValueError, OSError, KeyError, tarfile.TarError) as error:
            errors.append(dict(build=build, scenario_id=idx, reason=str(error)))
    if stop_rows:
        with (output / "stops.csv").open("x", newline="") as stream:
            writer = csv.DictWriter(stream, stop_rows[0].keys())
            writer.writeheader()
            writer.writerows(stop_rows)
    with (output / "independent-verdicts.jsonl").open("x") as stream:
        for result in rescored:
            print(json.dumps(result), file=stream)
    summary = dict(limits_sha256=LIMITS_SHA256, source=env["source"], counts=totals,
                   attempts=len(rows), archives=archives, paired_stop_events=len(stop_rows),
                   event_counts=dict(Counter(r["event"] for r in stop_rows)),
                   event_relations=dict(Counter(r["relation"] for r in stop_rows)),
                   distinct_csvs=len(hashes), distinct_fault_onsets=len(faults),
                   independently_scored=len(rescored),
                   archived_trial_errors=errors, observed_issues=issues)
    (output / "summary.json").write_text(json.dumps(summary, indent=2)+"\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = audit(args.run, args.output)
    print(json.dumps({k:v for k,v in result.items() if k not in ("archived_trial_errors","observed_issues")},indent=2))
    raise SystemExit(2 if result["archived_trial_errors"] else 0)
