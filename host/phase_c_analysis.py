"""Phase C adaptive reduction and evidence scoring for matched D7 runs."""

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re

from limits import LIMITS_SHA256, R1_MS
from matrix import LOADS, evaluate

LOAD_ORDER = tuple(LOADS)
MUTATIONS = {
    "M1": "Slow timeout",
    "M2": "Deadline update without lock",
    "M3": "Missing stale check",
    "M4": "Resume after one command",
    "M5": "Ignored timer error",
    "M6": "Wrong clock",
    "M7": "Motor priority below the hog",
    "M8": "Delayed log flush",
    "M9": "Accept expired command",
    "M10": "Recovery streak survives a gap",
}


def find_boundary(low, high, trial):
    """Find an adjacent PASS/FAIL pair in a known monotone fixture."""
    if low >= high:
        raise ValueError("Expected increasing bounds")
    probes = []

    def observe(jitter):
        verdict = trial(jitter)
        probes.append({"jitter_us": jitter, "verdict": verdict})
        return verdict

    lower, upper = observe(low), observe(high)
    if (lower, upper) != ("PASS", "FAIL"):
        return {"status": "INCONCLUSIVE", "passing": None, "failing": None, "probes": probes}
    while high - low > 1:
        middle = (low + high) // 2
        result = observe(middle)
        if result == "PASS":
            low = middle
        elif result == "FAIL":
            high = middle
        else:
            return {"status": "INCONCLUSIVE", "passing": low, "failing": high, "probes": probes}
    return {"status": "BRACKETED", "passing": low, "failing": high, "probes": probes}


def scenario(row):
    return row["fault"], row["load"], int(row["jitter_us"])


def reduce_counterexample(samples, seed):
    """Reduce load then jitter using only observed, agreeing evidence."""
    observed = defaultdict(list)
    for row in samples:
        observed[scenario(row)].append(row)
    probes = []

    def witness(fault, load, jitter):
        candidates = observed[fault, load, jitter]
        verdicts = {row["R1"] for row in candidates}
        verdict = next(iter(verdicts)) if len(verdicts) == 1 else "INCONCLUSIVE"
        probes.append({"fault": fault, "load": load, "jitter_us": jitter,
                       "verdict": verdict, "scenario_ids": [row["scenario_id"] for row in candidates]})
        return candidates[0] if verdict == "FAIL" else None

    fault, load, jitter = scenario(seed)
    current = witness(fault, load, jitter)
    if current is None:
        raise ValueError("Seed is not a consistently observed failure")
    for candidate in LOAD_ORDER[:LOAD_ORDER.index(load)]:
        match = witness(fault, candidate, jitter)
        if match is not None:
            current = match
            load = candidate
            break
    if jitter:
        lower_samples = {key[2] for key in observed if key[:2] == (fault, load) and 0 <= key[2] < jitter}
        for candidate in sorted({0} | lower_samples):
            match = witness(fault, load, candidate)
            if match is not None:
                current = match
                break
    return {"final": current, "probes": probes,
            "at_domain_floor": current["load"] == LOAD_ORDER[0] and int(current["jitter_us"]) == 0}


def classify_pairs(control, mutant):
    def index(rows):
        result = {}
        for row in rows:
            key = int(row["scenario_id"])
            if key in result:
                raise ValueError(f"Duplicate scenario ID {key}")
            result[key] = row
        return result

    controls, mutants = index(control), index(mutant)
    counts = Counter()
    detections = []
    controls_valid = bool(controls) and controls.keys() == mutants.keys()
    for key in sorted(controls.keys() | mutants.keys()):
        base, change = controls.get(key), mutants.get(key)
        if base and change and scenario(base) != scenario(change):
            raise ValueError(f"Mismatched scenario ID {key}")
        if base is None or base["R1"] not in {"PASS", "FAIL"}:
            controls_valid = False
        if base is not None and base["R1"] == "FAIL":
            counts["CONTROL_FAIL"] += 1
        elif (base is None or change is None or base["R1"] != "PASS"
              or change["R1"] not in {"PASS", "FAIL"}):
            counts["INCONCLUSIVE"] += 1
        elif change["R1"] == "FAIL":
            counts["DETECTED"] += 1
            detections.append(key)
        else:
            counts["SURVIVED"] += 1
    status = "DETECTED" if counts["DETECTED"] else "SURVIVED" if counts["SURVIVED"] else "INCONCLUSIVE"
    return {"status": status, "counts": dict(counts), "detected_scenarios": detections,
            "all_controls_valid": controls_valid, "control_false_alarms": counts["CONTROL_FAIL"]}


def verified_trials(run, build, revision):
    trial_root = run / "trials" / build
    campaign = json.loads((trial_root / "campaign.json").read_text())
    environment = json.loads((trial_root / "environment.json").read_text())
    expected = (build, 42, 200, LIMITS_SHA256)
    if tuple(campaign[k] for k in ("build", "seed", "requested_trials", "limits_sha256")) != expected:
        raise ValueError(f"Campaign manifest mismatch for {build}")
    if (environment["source"] != {"kind": "git archive", "commit": revision}
            or environment["limits_sha256"] != LIMITS_SHA256
            or not environment["accelerator"]["enabled"]):
        raise ValueError(f"Unqualified provenance for {build}")
    with (trial_root / "results.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if [int(row["scenario_id"]) for row in rows] != list(range(200)):
        raise ValueError(f"Trial ledger incomplete for {build}")
    for row in rows:
        if row["build"] != build:
            raise ValueError(f"Wrong build in row {row['scenario_id']}")
        if row["R1"] in {"PASS", "FAIL"}:
            case = trial_root / f"{int(row['scenario_id']):03d}"
            raw = evaluate((case / "motor.csv").read_text(), (case / "terminal.log").read_text(),
                           LOADS[row["load"]][1])
            for key in ("R1", "t0_ns", "t_stop_ns", "stop_latency_ms"):
                if str(raw[key]) != row[key]:
                    raise ValueError(f"Stored and raw verdict disagree in {case}: {key}")
    return rows


def campaign_results(run):
    revision = (run / "source/.chaoslab-source-commit").read_text().strip()
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("Missing archived source identity")
    def digest(name):
        return hashlib.sha256((run / name).read_bytes()).hexdigest()

    binary_hashes = {}
    for line in (run / "binaries.sha256").read_text().splitlines():
        wanted, path = line.split(maxsplit=1)
        name = path.strip().rsplit("/", 1)[-1]
        if name in binary_hashes or digest(name) != wanted:
            raise ValueError(f"Binary provenance mismatch: {name}")
        binary_hashes[name] = wanted
    for build in ("motor_buggy", "motor_fixed"):
        deployed = binary_hashes.get(f"{build}.deployed")
        if not deployed or digest(build) != deployed:
            raise ValueError(f"Deployed bytes differ for {build}")
    if binary_hashes["motor_buggy.deployed"] == binary_hashes["motor_fixed.deployed"]:
        raise ValueError("Mutant and control binaries are identical")
    commands = (run / "run.sh").read_text()
    for build, delay in (("motor_buggy", 100), ("motor_fixed", 30)):
        if f'-DSTALE_TIMEOUT_MS={delay} -o "$out/{build}" target/motor.c' not in commands:
            raise ValueError(f"Missing recorded M1 build switch for {build}")
    buggy = verified_trials(run, "motor_buggy", revision)
    fixed = verified_trials(run, "motor_fixed", revision)
    seed = next(row for row in buggy if scenario(row) == ("freeze", "p49x2", 9900))
    reduction = reduce_counterexample(buggy, seed)
    known_boundary = find_boundary(0, 9900, lambda jitter: "FAIL" if jitter >= 4310 else "PASS")
    matrix = {key: {"mutation": label, "status": "UNTESTED"} for key, label in MUTATIONS.items()}
    matrix["M1"].update(classify_pairs(fixed, buggy))
    matrix["M1"]["scope"] = "D7 legacy target/motor.c with a 100 ms mutant and 30 ms control"
    return {
        "limits_sha256": LIMITS_SHA256, "r1_limit_ms": R1_MS, "source_commit": revision,
        "P6": {"known_boundary_fixture": known_boundary, "D7_freeze_witness": reduction,
               "live_replay": "pending after guest storage failure"},
        "P7": matrix,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    result = campaign_results(args.campaign)
    with args.out.open("x") as output:
        json.dump(result, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
