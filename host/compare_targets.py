"""Compare two completed runs side by side (for example the QEMU VM and the real PC). Host only; it reads saved files and produces no verdict.

It never merges the two sets, never ranks them, and refuses (exit 3) runs that are not comparable: different rules or limits hashes, a missing
file, rows made with other rules, or different builds. Errored trials are counted, never dropped.
usage: compare_targets.py RUN_A RUN_B [--label-a VM] [--label-b HP]   (each RUN is a supervised_d7_* folder)
"""
import argparse
import json
import math
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import intervals

VERDICTS = {"PASS", "FAIL", "INCONCLUSIVE", "N/A"}
LATENCY_FIELDS = ("stop_latency_ms", "max_tick_late_ms", "max_main_late_ms")
RANKING = ("better", "worse", "faster", "slower", "superior", "inferior", "outperform", "best", "worst")
FILES = ("results.jsonl", "predeclared.json", "completion.json", "environment.json")


class NotComparable(Exception):
    pass


def ranking_words(text):
    """Words that rank one platform over the other; the report must contain none of them."""
    return sorted({w for w in re.findall(r"[a-z]+", text.lower()) if w in RANKING})


def load_run(folder):
    folder = Path(folder)
    for name in FILES:
        if not (folder / name).is_file():
            raise NotComparable(f"{folder}: missing {name}")
    try:
        rows = [json.loads(line) for line in (folder / "results.jsonl").read_text().splitlines() if line.strip()]
        pre = json.loads((folder / "predeclared.json").read_text())
        env = json.loads((folder / "environment.json").read_text())
    except (OSError, ValueError) as exc:
        raise NotComparable(f"{folder}: unreadable file ({exc})")
    if not rows:
        raise NotComparable(f"{folder}: no trials")
    if not isinstance(pre.get("rules_sha256"), str):
        raise NotComparable(f"{folder}: predeclared.json has no rules_sha256")
    if pre.get("limits_sha256") is not None and not isinstance(pre["limits_sha256"], str):
        raise NotComparable(f"{folder}: predeclared.json has an unreadable limits_sha256")
    if any(r.get("rules_sha256") != pre["rules_sha256"] for r in rows):
        raise NotComparable(f"{folder}: some trials were made with other rules than the run declared")
    return {"folder": folder, "rows": rows, "pre": pre, "env": env}


def rule_columns(rows):
    cols = []
    for key in rows[0]:
        values = {r.get(key) for r in rows}
        if values <= VERDICTS and values & {"PASS", "FAIL"}:
            cols.append(key)
    return cols


def quantile_ci(values, q, confidence=0.95):
    """Distribution-free interval for the q-quantile from order statistics; None when there are too few values."""
    v = sorted(values)
    n = len(v)
    alpha = (1 - confidence) / 2
    def cdf(k):  # P(Binomial(n, q) <= k)
        return sum(math.comb(n, i) * q**i * (1 - q) ** (n - i) for i in range(0, k + 1))
    lo = max((k for k in range(0, n) if cdf(k) <= alpha), default=None)    # index of the lower bound is lo (0-based), P(X<=lo) <= alpha
    hi = min((k for k in range(0, n) if cdf(k) >= 1 - alpha), default=None)
    if lo is None or hi is None or lo >= hi:
        return None
    return v[lo], v[hi]


def numbers(rows, build, field):
    return [r[field] for r in rows if r["build"] == build and isinstance(r.get(field), (int, float)) and not isinstance(r.get(field), bool)]


def fmt(x):
    return f"{x:.2f}"


def compare(run_a, run_b, label_a="A", label_b="B"):
    a, b = load_run(run_a), load_run(run_b)
    for key, what in (("rules_sha256", "rules"), ("limits_sha256", "limits")):
        if a["pre"].get(key) != b["pre"].get(key):
            raise NotComparable(f"different {what} ({str(a['pre'].get(key))[:12]} against {str(b['pre'].get(key))[:12]}): the two runs did not use the same {what} file")
    builds_a = {r["build"] for r in a["rows"]}
    builds_b = {r["build"] for r in b["rows"]}
    if builds_a != builds_b:
        raise NotComparable(f"different builds ({sorted(builds_a)} against {sorted(builds_b)})")
    sides = ((label_a, a), (label_b, b))
    out = [f"# {label_a} and {label_b}, side by side", "",
           "The two sets are reported separately and never merged. This page ranks nothing; a difference is shown with both intervals and is not explained here.", "",
           f"- Rules sha256 (same on both sides): {a['pre']['rules_sha256']}",
           (f"- Limits sha256 (same on both sides): {a['pre']['limits_sha256']}" if a["pre"].get("limits_sha256")
            else "- Limits sha256: not recorded by either run (the rules file carries its own limits)"), ""]
    for label, run in sides:
        out.append(f"- {label}: {len(run['rows'])} trials, folder {run['folder']}")
    out += ["", "## Clock and machine (as measured in the preflight of each run)", ""]
    for label, run in sides:
        env = run["env"]
        rate = env.get("clock_drift", {}).get("host_per_guest_elapsed_rate_bounds")
        rate_text = f"{rate[0]:.4f} to {rate[1]:.4f}" if rate else "not recorded"
        out.append(f"- {label}: processors {env.get('guest_cpus', 'not recorded')}; clock period {env.get('clock_period_ns')} ns, resolution {env.get('clock_resolution_ns')} ns; host/guest clock rate bounds {rate_text}")
    for build in sorted(builds_a):
        out += ["", f"## {build}", ""]
        cols = rule_columns(a["rows"]) or rule_columns(b["rows"])
        for label, run in sides:
            rows = [r for r in run["rows"] if r["build"] == build]
            errors = sum(1 for r in rows if r.get("error"))
            out.append(f"- {build}, {label}: {len(rows)} trials, errored trials: {errors}")
            for col in cols:
                decided = [r[col] for r in rows if r.get(col) in ("PASS", "FAIL")]
                p, f = decided.count("PASS"), decided.count("FAIL")
                n = p + f
                inc = sum(1 for r in rows if r.get(col) == "INCONCLUSIVE")
                if n:
                    interval = f"95% interval for the failure rate {intervals.cp_lower(f, n) * 100:.2f}% to {intervals.cp_upper(f, n) * 100:.2f}%"
                else:
                    interval = "no decided trials"
                out.append(f"  - {build} {col} {label}: PASS {p} FAIL {f} INCONCLUSIVE {inc} (decided {n}); {interval}")
        for field in LATENCY_FIELDS:
            for label, run in sides:
                v = numbers(run["rows"], build, field)
                if not v:
                    continue
                med, hi = quantile_ci(v, 0.5), None
                ci = f"95% interval for the median {fmt(med[0])} to {fmt(med[1])} ms" if med else "interval for the median: too few trials"
                spread = max(v) - min(v)
                out.append(f"  - {field} {label}: n={len(v)}, min {fmt(min(v))}, median {fmt(sorted(v)[len(v) // 2])}, max {fmt(max(v))} ms, spread (max - min) {fmt(spread)} ms; {ci}")
    return "\n".join(out) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_a", type=Path)
    parser.add_argument("run_b", type=Path)
    parser.add_argument("--label-a", default="A")
    parser.add_argument("--label-b", default="B")
    args = parser.parse_args(argv)
    try:
        text = compare(args.run_a, args.run_b, args.label_a, args.label_b)
    except NotComparable as exc:
        print(f"NOT COMPARABLE: {exc}", file=sys.stderr)
        return 3
    words = ranking_words(text)
    if words:                                   # the page itself must never rank; this guards a future edit
        print(f"INTERNAL ERROR: ranking words in the report: {words}", file=sys.stderr)
        return 3
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
