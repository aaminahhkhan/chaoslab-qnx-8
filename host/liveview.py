"""S4: terminal live view of a campaign, built only from the raw ledger of the run.

Rule lights, a gauge of the safe-state time against the limit with its margin, a latency histogram, the running
scenario and a drop counter. INCONCLUSIVE and missing evidence are counted and printed; zero is printed too."""
import json
from pathlib import Path

BINS = 10
SPAN = 1.5  # histogram covers 0 to SPAN x limit, the rest is counted as overflow
ANSI = {"PASS": "\x1b[32m", "FAIL": "\x1b[31m", "INCONCLUSIVE": "\x1b[33m", "N/A": "\x1b[90m"}
RESET = "\x1b[0m"


def _read_ledger(path):
    try:
        raw = Path(path).read_text()
    except OSError:
        return [], 0, False
    rows, bad, partial = [], 0, False
    lines = raw.split("\n")
    tail = lines.pop()  # text after the last newline: a line still being written (or empty)
    for line in lines:
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(row, dict):
            rows.append(row)
        else:
            bad += 1
    if tail:
        partial = True
    return rows, bad, partial


def _verdict(value):
    return value if value in ("PASS", "FAIL", "INCONCLUSIVE") else "INCONCLUSIVE"


def snapshot(run_dir, target, cases=None):
    run = Path(run_dir)
    try:
        declared = json.loads((run / "predeclared.json").read_text())
    except (OSError, ValueError):
        declared = {}
    scenarios = declared.get("cases") or []
    total = len(scenarios) or cases or 0
    builds = declared.get("builds") or [b["name"] for b in target.builds]
    rows, bad, partial = _read_ledger(run / "results.jsonl")
    complete = (run / "completion.json").is_file()
    primary = target.rule(target.primary_rule)
    limit = primary["limit_ms"]
    out = {"target": target.name, "adapter_level": target.adapter_level, "complete": complete,
           "partial_line": partial, "total": total, "builds": {}, "primary": target.primary_rule}
    missing = 0
    earlier_done = True
    for build in builds:
        mine = [r for r in rows if r.get("build") == build]
        entry = {"role": target.roles.get(build, "unknown"), "done": len(mine), "rules": {}}
        for rule in target.rules:
            rid = rule["id"]
            applicable = [r for r in mine if r.get(rid) != "N/A"]
            counts = {"PASS": 0, "FAIL": 0, "INCONCLUSIVE": 0}
            for r in applicable:
                counts[_verdict(r.get(rid))] += 1
            entry["rules"][rid] = {"counts": counts, "last": _verdict(applicable[-1].get(rid)) if applicable else None,
                                   "limit_ms": rule.get("limit_ms")}
        latencies = [r["stop_latency_ms"] for r in mine if isinstance(r.get("stop_latency_ms"), (int, float))]
        counts = [0] * BINS
        overflow = 0
        for v in latencies:
            index = int(v / (limit * SPAN) * BINS)
            if v < 0 or index >= BINS:
                overflow += 1
            else:
                counts[index] += 1
        entry["histogram"] = {"counts": counts, "overflow": overflow, "bin_ms": limit * SPAN / BINS}
        last = latencies[-1] if latencies else None
        entry["gauge"] = {"limit_ms": limit, "last_ms": last, "margin_ms": None if last is None else limit - last,
                          "rule": target.primary_rule, "kind": primary["kind"]}
        entry["last_scenario"] = ({k: mine[-1].get(k) for k in ("fault", "load", "jitter_us")} if mine else None)
        entry["running"] = None
        if not complete and earlier_done and len(mine) < total and scenarios:
            fault, load, jitter = scenarios[len(mine)]
            entry["running"] = {"index": len(mine), "fault": fault, "load": load, "jitter_us": jitter}
        earlier_done = earlier_done and total and len(mine) >= total
        missing += sum(1 for r in mine if r.get("error") or any(
            _verdict(r.get(x["id"])) == "INCONCLUSIVE" for x in target.rules if r.get(x["id"]) != "N/A"))
        out["builds"][build] = entry
    out["drops"] = {"evidence_missing": missing, "unreadable_lines": bad,
                    "recorder_ring": "not reported by this target (no /dev/chaoslab in its trials)"}
    return out


def _tag(text, verdict, color):
    return f"{ANSI.get(verdict, '')}{text}{RESET}" if color and verdict in ANSI else text


def _gauge(g, width=40):
    top = g["limit_ms"] * SPAN
    if g["last_ms"] is None:
        return "(no measured trial yet)"
    pos = min(width - 1, max(0, int(g["last_ms"] / top * width)))
    tick = min(width - 1, int(g["limit_ms"] / top * width))
    bar = ["-"] * width
    bar[tick] = "|"
    bar[pos] = "#"
    if g.get("kind") == "stop_not_before":   # an earliest-time rule: below the limit is the violation
        return (f"0 [{''.join(bar)}] {top:g} ms\n    last {g['last_ms']:.2f} ms, earliest allowed {g['limit_ms']:g} ms"
                + ("  TOO EARLY" if g["last_ms"] < g["limit_ms"] else ""))
    over = g["margin_ms"] < 0
    return (f"0 [{''.join(bar)}] {top:g} ms\n    last {g['last_ms']:.2f} ms, limit {g['limit_ms']:g} ms, "
            f"margin {g['margin_ms']:+.2f} ms" + ("  OVER LIMIT" if over else ""))


def render(snap, target, color=False):
    lines = [f"ChaosLab live view: target {snap['target']}, adapter level {snap['adapter_level']}, "
             f"{'COMPLETE' if snap['complete'] else 'running'}"]
    for build, b in snap["builds"].items():
        role = "planted bug" if b["role"] == "planted_bug" else b["role"]
        lines += ["", f"== {build} ({role}): {b['done']}/{snap['total']} trials"]
        lights = []
        for rid, r in b["rules"].items():
            c = r["counts"]
            lights.append(_tag(f"[{r['last'] or '-':>12}]", r["last"], color)
                          + f" {rid} P{c['PASS']} F{c['FAIL']} I{c['INCONCLUSIVE']}")
        lines += ["  rules: " + lights[0]] + ["         " + x for x in lights[1:]]
        lines.append(f"  {snap['primary']} gauge: " + _gauge(b["gauge"]).replace("\n    ", "\n    "))
        h = b["histogram"]
        peak = max(h["counts"] + [h["overflow"], 1])
        lines.append(f"  histogram (latency, {h['bin_ms']:.1f} ms bins):")
        for i, n in enumerate(h["counts"]):
            lines.append(f"    {i * h['bin_ms']:6.1f}+ {'#' * round(24 * n / peak):<24} {n}")
        lines.append(f"    overflow {'#' * round(24 * h['overflow'] / peak):<24} {h['overflow']}")
        last, run = b["last_scenario"], b["running"]
        if last:
            lines.append(f"  timeline, last trial: fault {last['fault']}, load {last['load']}, jitter {last['jitter_us']} us")
            if b["gauge"]["last_ms"] is not None:
                lines.append(f"    fault onset -> safe state {b['gauge']['last_ms']:.2f} ms")
        if run:
            lines.append(f"  running now: trial {run['index']}: fault {run['fault']}, load {run['load']}, "
                         f"jitter {run['jitter_us']} us")
    d = snap["drops"]
    lines += ["", f"dropped records: evidence missing: {d['evidence_missing']} "
                  "(trials with an error or INCONCLUSIVE)",
              f"  unreadable ledger lines: {d['unreadable_lines']}" + ("; a line is being written" if snap["partial_line"] else ""),
              f"  recorder ring: {d['recorder_ring']}"]
    return "\n".join(lines) + "\n"
