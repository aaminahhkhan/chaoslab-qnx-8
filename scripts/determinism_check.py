#!/usr/bin/env python3
"""Q5: do two finished runs with the same seed agree? Usage: determinism_check.py RUN_A RUN_B   (each an `--out` folder of `chaoslab run`).
Files only, no guest. Compared: the scenario list (byte for byte), whether that list is what the seed produces under the recorded rules,
the order of the ledger rows, and the per-build verdicts. Per-trial timings are expected to differ and are NOT compared.
Exit 0 same (DETERMINISM_OK) | 1 a difference, reported as a finding | 2 INCONCLUSIVE (a file is missing or the ledger is incomplete)
| 3 not a same-seed, same-rules comparison. A difference is never retried away."""
import json
from pathlib import Path
import sys

HOST = Path(__file__).resolve().parents[1] / "host"
sys.path.insert(0, str(HOST))

import rules  # noqa: E402


class Incomplete(Exception):
    pass


def _json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise Incomplete(f"cannot read {path}: {error}")


def load_run(folder):
    folder = Path(folder)
    inner = sorted(p for p in folder.glob("supervised_*") if (p / "predeclared.json").is_file())
    if len(inner) != 1:
        raise Incomplete(f"{folder}: expected exactly one supervised_* folder with predeclared.json, found {len(inner)}")
    inner = inner[0]
    plan = _json(inner / "predeclared.json")
    verdict = _json(folder / "suite-verdict.json")
    rows = []
    try:
        for line in (inner / "results.jsonl").read_text().splitlines():
            rows.append(json.loads(line))
    except (OSError, ValueError) as error:
        raise Incomplete(f"cannot read the ledger of {folder}: {error}")
    for key in ("seed", "cases", "builds", "rules_sha256"):
        if key not in plan:
            raise Incomplete(f"{folder}: predeclared.json has no '{key}'")
    if not isinstance(verdict.get("verdicts"), dict) or not verdict["verdicts"]:
        raise Incomplete(f"{folder}: suite-verdict.json has no verdicts")
    return dict(folder=folder, inner=inner, plan=plan, verdict=verdict, rows=rows)


def _produced_by_seed(run):
    """The list the recorded rules file produces for the recorded seed and count."""
    target, how = rules.for_run(run["inner"])
    if how != "recorded":
        raise Incomplete(f"{run['folder']}: no recorded rules.toml, so the list cannot be regenerated")
    if target.sha256 != run["plan"]["rules_sha256"]:
        raise Incomplete(f"{run['folder']}: rules.toml does not match the recorded rules hash")
    return [list(c) for c in target.scenarios(len(run["plan"]["cases"]), run["plan"]["seed"])]


def compare(folder_a, folder_b):
    facts, problems = {}, []
    try:
        a, b = load_run(folder_a), load_run(folder_b)
    except Incomplete as error:
        return 2, facts, [str(error)]
    pa, pb = a["plan"], b["plan"]
    for key, label in (("seed", "seed"), ("rules_sha256", "rules hash"), ("builds", "builds")):
        if pa[key] != pb[key]:
            problems.append(f"not a same-seed, same-rules comparison: the {label} differs ({pa[key]!r} vs {pb[key]!r})")
    if problems:
        return 3, facts, problems
    facts.update(seed=pa["seed"], scenarios=len(pa["cases"]), builds=pa["builds"])
    if json.dumps(pa["cases"]) != json.dumps(pb["cases"]):
        problems.append("the scenario list differs between the two runs (order or content)")
    try:
        for name, run in (("A", a), ("B", b)):
            if _produced_by_seed(run) != run["plan"]["cases"]:
                problems.append(f"run {name}: the scenario list is not what the seed produces under the recorded rules")
    except Incomplete as error:
        return 2, facts, [str(error)]
    expected = [tuple(c) for c in pa["cases"]]
    for name, run in (("A", a), ("B", b)):
        for build in pa["builds"]:
            seen = [(r.get("fault"), r.get("load"), r.get("jitter_us")) for r in run["rows"] if r.get("build") == build]
            if len(seen) != len(expected):
                return 2, facts, [f"run {name}: build {build} has {len(seen)} ledger rows, the plan has {len(expected)} (incomplete, so INCONCLUSIVE)"]
            if seen != expected:
                problems.append(f"run {name}: the ledger rows of build {build} are not in the planned scenario order")
    va, vb = a["verdict"]["verdicts"], b["verdict"]["verdicts"]
    facts["verdicts_a"], facts["verdicts_b"] = va, vb
    for build in sorted(set(va) | set(vb)):
        if va.get(build) != vb.get(build):
            problems.append(f"verdict differs for build {build}: {va.get(build)} vs {vb.get(build)}")
    if a["verdict"].get("exit_code") != b["verdict"].get("exit_code"):
        problems.append(f"exit code differs: {a['verdict'].get('exit_code')} vs {b['verdict'].get('exit_code')}")
    return (1 if problems else 0), facts, problems


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 3
    code, facts, problems = compare(argv[1], argv[2])
    print(json.dumps(facts, sort_keys=True))
    for p in problems:
        print("PROBLEM:", p)
    print({0: "DETERMINISM_OK", 1: "DETERMINISM_DIFFERENCE", 2: "DETERMINISM_INCONCLUSIVE", 3: "DETERMINISM_NOT_COMPARABLE"}[code])
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
