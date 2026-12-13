#!/usr/bin/env python3
"""ChaosLab harness: run many fault scenarios against the QNX VM and check rule R1.

Examples (run from the repo root, after ./scripts/deploy.sh):
    python3 host/chaoslab.py --build motor_buggy --n 40 --seed 42
    python3 host/chaoslab.py --build motor_fixed --n 40 --seed 42

Every number comes from timestamps taken ON the QNX target (one clock).
The host only starts the programs, applies the fault and collects the log.
"PASS" means: no violation seen in the runs we did. It is not a proof.
"""
import argparse
import csv
import json
import os
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze  # noqa: E402

import guest_config  # noqa: E402

_GUEST = guest_config.load()
QIP = _GUEST.address
QPATH = "export PATH=/system/bin:/proc/boot:/usr/bin:/bin"
SSH = ["ssh", "-p", str(_GUEST.port), "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=10", f"{_GUEST.ssh_user}@{QIP}"]
LIMIT_MS = analyze.LIMIT_MS


def remote(cmd, capture=False, timeout=40):
    """Run one command on the QNX VM over ssh."""
    return subprocess.run(
        SSH + [f"{QPATH}; {cmd}"],
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        stderr=subprocess.PIPE, text=True, timeout=timeout)


def make_scenarios(n, seed, faults):
    """Same seed -> same list. A fixed grid first, then random jitter values."""
    rng = random.Random(seed)
    grid = [0, 2500, 5000, 7500, 9900]          # microseconds into nav's 10 ms cycle
    scen = [{"fault": f, "jitter_us": j} for f in faults for j in grid]
    while len(scen) < n:
        scen.append({"fault": rng.choice(faults), "jitter_us": rng.randint(0, 9900)})
    scen = scen[:n]
    for i, s in enumerate(scen):
        s["id"] = i
    return scen


def run_one(build, sc, log_path):
    """Run one scenario. Returns (latency_ms or None, error text or None)."""
    remote("/tmp/inject shutdown; slay motor_buggy; slay motor_fixed; slay nav; "
           "rm -f /tmp/motor.csv /tmp/nav.pid; true")
    remote(f"/tmp/{build} >/tmp/motor.out 2>&1 </dev/null &")
    time.sleep(1.0)
    remote("/tmp/nav >/tmp/nav.out 2>&1 </dev/null &")
    time.sleep(1.0)                                   # nav runs normally for a moment
    pid = remote("cat /tmp/nav.pid", capture=True).stdout.strip()
    if not pid.isdigit():
        return None, "could not read nav pid"
    remote(f"/tmp/inject {sc['fault']} {pid} {sc['jitter_us']}")
    time.sleep(0.6)
    remote("/tmp/inject dump")
    text = remote("cat /tmp/motor.csv", capture=True).stdout
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(text)
    remote(f"kill -9 {pid}; /tmp/inject shutdown; true")   # also removes a frozen nav
    res, err = analyze.analyze(str(log_path))
    if res is None:
        return None, err
    return res["latency_ms"], err


def verdict(latency_ms):
    if latency_ms is None:
        return "ERROR"
    return "PASS" if latency_ms <= LIMIT_MS else "FAIL"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build", required=True, choices=["motor_buggy", "motor_fixed"])
    ap.add_argument("--n", type=int, default=40, help="number of scenarios (default 40)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--faults", default="kill,freeze")
    ap.add_argument("--stop-on-fail", action="store_true", help="stop at the first violation")
    ap.add_argument("--repro", type=int, default=5, help="re-run the first failing scenario this many times")
    ap.add_argument("--out", default="results")
    a = ap.parse_args()

    out = Path(a.out)
    out.mkdir(exist_ok=True)
    from run_fingerprint import record_environment
    record_environment(out / "environment.json")
    scen = make_scenarios(a.n, a.seed, a.faults.split(","))
    print(f"build={a.build} seed={a.seed} scenarios={len(scen)} target=root@{QIP}")

    rows, first_fail = [], None
    for sc in scen:
        log = out / "logs" / a.build / f"{sc['id']:03d}_{sc['fault']}_{sc['jitter_us']}.csv"
        try:
            lat, err = run_one(a.build, sc, log)
        except Exception as e:                       # keep going; record the problem
            lat, err = None, f"harness error: {e}"
        v = verdict(lat)
        rows.append({"scenario_id": sc["id"], "build": a.build, "fault": sc["fault"],
                     "jitter_us": sc["jitter_us"],
                     "stop_latency_ms": "" if lat is None else f"{lat:.3f}",
                     "R1": v, "error": err or "", "log": str(log)})
        shown = "n/a" if lat is None else f"{lat:7.2f} ms"
        print(f"#{sc['id']:03d} {sc['fault']:6s} jitter={sc['jitter_us']:5d}us -> {shown}  {v}"
              + (f"  ({err})" if err else ""), flush=True)
        if v == "FAIL" and first_fail is None:
            first_fail = (sc, lat)
            (out / f"counterexample_{a.build}.json").write_text(json.dumps(
                {"build": a.build, "seed": a.seed, "scenario": sc, "stop_latency_ms": lat,
                 "limit_ms": LIMIT_MS, "rule": "R1"}, indent=2))
            if a.stop_on_fail:
                break

    csv_path = out / f"results_{a.build}.csv"
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    lats = sorted(float(r["stop_latency_ms"]) for r in rows if r["stop_latency_ms"])
    bad = sum(1 for r in rows if r["R1"] == "FAIL")
    errors = sum(1 for r in rows if r["R1"] == "ERROR")
    passed = len(rows) - bad - errors
    print("\n=== summary ===")
    print(f"runs={len(rows)}  PASS={passed}  FAIL={bad}  ERROR={errors}")
    if lats:
        print(f"stop latency ms: min={lats[0]:.2f} median={statistics.median(lats):.2f} "
              f"p95={analyze.pct(lats, 95):.2f} p99={analyze.pct(lats, 99):.2f} max={lats[-1]:.2f}  (limit {LIMIT_MS:.0f})")
    if bad == 0 and errors == 0:
        print(f"Result: no R1 violation in {len(rows)} runs (this is not a proof).")
    elif first_fail is not None:
        sc, lat = first_fail
        print(f"First violation: scenario #{sc['id']} {sc['fault']} jitter={sc['jitter_us']}us "
              f"latency={lat:.2f} ms. Saved counterexample_{a.build}.json")
        if a.repro > 0:
            hits = 0
            for k in range(a.repro):
                lat2, _ = run_one(a.build, sc, out / "logs" / a.build / f"repro_{k}.csv")
                hits += verdict(lat2) == "FAIL"
            print(f"Reproduced {hits} of {a.repro} times (timing is statistical, not exactly repeatable).")
    print(f"Saved {csv_path}")
    return 0 if bad == 0 and errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
