#!/usr/bin/env python3
"""Read one motor log (CSV) and check rule R1: motor must be STOPPED within 50 ms of the fault."""
import csv
import sys

from limits import R1_MS as LIMIT_MS


def pct(sorted_vals, p):
    if not sorted_vals:
        return float("nan")
    k = (len(sorted_vals) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def analyze(path):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return None, "log is empty"

    markers = [r for r in rows if r["event"] == "MARKER"]
    if not markers:
        return None, "no MARKER row: the fault was never recorded"
    t0 = int(markers[0]["b"])                       # t_fault_ns, taken just before the fault

    # Sanity check (test T-B1): gaps between commands before the fault.
    cmd_t = [int(r["t_ns"]) for r in rows if r["event"] == "CMD_RX" and int(r["t_ns"]) < t0]
    gaps = sorted((b - a) / 1e6 for a, b in zip(cmd_t, cmd_t[1:]))

    stops = [r for r in rows if r["event"] == "STOP" and int(r["t_ns"]) >= t0]
    if not stops:
        return {"gaps": gaps, "latency_ms": None}, "no STOP after the fault"
    latency_ms = (int(stops[0]["t_ns"]) - t0) / 1e6
    return {"gaps": gaps, "latency_ms": latency_ms}, None


def main():
    if len(sys.argv) != 2:
        print("usage: analyze.py motor_log.csv")
        return 2
    res, err = analyze(sys.argv[1])
    if res is None:
        print("ERROR:", err)
        return 2
    g = res["gaps"]
    if g:
        print(f"command gaps before fault (ms): n={len(g)} median={pct(g, 50):.2f} "
              f"p99={pct(g, 99):.2f} max={g[-1]:.2f}   (expect about 10)")
    if err:
        print("R1: FAIL -", err)
        return 1
    ok = res["latency_ms"] <= LIMIT_MS
    print(f"stop latency: {res['latency_ms']:.2f} ms  (limit {LIMIT_MS:.0f} ms)")
    print("R1:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
