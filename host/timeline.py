"""S3: counterexample timeline (PNG and self-contained HTML) from raw trial evidence and a replay ledger."""
import csv
import hashlib
import html
import io
import json
import re
from pathlib import Path

import probe
import rules as rules_module


def _read_rows(path):
    reader = csv.DictReader(io.StringIO(Path(path).read_text()))
    if reader.fieldnames != ["t_ns", "event", "a", "b"]:
        raise ValueError("Unexpected motor CSV header")
    rows = []
    for row in reader:
        if None in row or any(v is None for v in row.values()):
            raise ValueError("Incomplete motor CSV row")
        rows.append((int(row["t_ns"]), row["event"], int(row["a"]), int(row["b"])))
    return sorted(rows)


def _line_trial(d, name):
    terminal = (d / "terminal.log").read_text()
    hz, before, after = probe.fault_clock(terminal)
    post = [r for r in probe.probe_records((d / name).read_text()) if r[1].after >= before.before]
    if not post:
        raise ValueError("No safe-state probe after fault onset: the trial cannot be drawn")
    return {"fault_onset_ns": before.before, "marker_ms": None,
            "stop_ms": round((post[0][1].after - before.before) / 1e6, 3), "commands_ms": [],
            "last_command_age_ms": None, "actuator_ms": None, "trial": d.name}


def load_trial(trial_dir, adapter_format="recorder_csv", name="motor.csv"):
    d = Path(trial_dir)
    if adapter_format == "line":
        try:
            return _line_trial(d, name)
        except OSError as error:
            raise ValueError(f"Trial evidence unreadable: {error}") from error
    try:
        rows = _read_rows(d / name)
        terminal = (d / "terminal.log").read_text()
    except OSError as error:
        raise ValueError(f"Trial evidence unreadable: {error}") from error
    markers = [(t, b) for t, event, a, b in rows if event == "MARKER" and a == 1]
    t0s = re.findall(r"\bt0=(\d+)", terminal)
    if len(markers) != 1 or t0s != [str(markers[0][1])]:
        raise ValueError("Fault marker missing, duplicated or inconsistent with the injector output")
    marker_t, t0 = markers[0]
    stop = next((t for t, event, _, _ in rows if event == "STOP" and t >= t0), None)
    if stop is None:
        raise ValueError("No STOP after fault onset: the trial cannot be drawn")
    commands = [(t - t0) / 1e6 for t, event, _, _ in rows if event == "CMD_RX"]
    before = [c for c in commands if c < 0]
    actuator = re.findall(r"^ACTUATOR .*\bbefore=(\d+)", terminal, re.M)
    return {"fault_onset_ns": t0, "marker_ms": round((marker_t - t0) / 1e6, 3),
            "stop_ms": round((stop - t0) / 1e6, 3), "commands_ms": commands,
            "last_command_age_ms": round(-max(before), 3) if before else None,
            "actuator_ms": round((int(actuator[0]) - t0) / 1e6, 3) if len(actuator) == 1 else None,
            "trial": d.name}


def _ledger(run):
    path = Path(run) / "results.jsonl"
    try:
        raw = path.read_bytes()
        rows = [json.loads(line) for line in raw.decode().splitlines()]
    except (OSError, ValueError) as error:
        raise ValueError(f"Unreadable ledger: {error}") from error
    if not rows:
        raise ValueError("Ledger is empty")
    return rows, hashlib.sha256(raw).hexdigest()


def select_counterexample(run):
    rows, digest = _ledger(run)
    target, provenance = rules_module.for_run(run)
    planted, candidates = target.planted()[0], target.candidates()[0]
    rule = target.detected_by(planted)
    frozen = target.frozen_limits
    twin_rows = {r["scenario_id"]: r for r in rows if r.get("build") == candidates}
    for r in sorted((r for r in rows if r.get("build") == planted and r.get(rule) == "FAIL"),
                    key=lambda r: r["scenario_id"]):
        twin = twin_rows.get(r["scenario_id"])
        same = twin and twin.get("rules_sha256") == r.get("rules_sha256") and (
            not frozen or twin.get("limits_sha256") == r.get("limits_sha256") == _limits())
        if same and twin.get(rule) == "PASS":
            i = f"{r['scenario_id']:03d}"
            seed = None
            try:
                seed = json.loads((Path(run) / "predeclared.json").read_text()).get("seed")
            except (OSError, ValueError):
                pass
            return {"run": str(Path(run).resolve()), "scenario_id": r["scenario_id"], "seed": seed,
                    "scenario": {"fault": r["fault"], "load": r["load"], "jitter_us": r["jitter_us"]},
                    "planted_build": planted, "candidate_build": candidates, "rule": rule,
                    "limit_ms": float(target.rule(rule)["limit_ms"]), "rule_kind": target.rule(rule)["kind"], "adapter_format": target.adapter["format"],
                    "adapter_file": target.adapter["file"], "rules_sha256": r.get("rules_sha256"),
                    "rules_file": _declared(run, "rules_file"), "adapter_level": target.adapter_level,
                    "buggy_trial": str(Path(run).resolve() / "trials" / planted / i),
                    "fixed_trial": str(Path(run).resolve() / "trials" / candidates / i),
                    "ledger_sha256": digest, "limits_sha256": _limits() if frozen else None}
    raise ValueError("No failing buggy trial with a passing fixed trial of the same scenario")


def _limits():
    from limits import LIMITS_SHA256
    return LIMITS_SHA256


def _declared(run, key):
    try:
        return json.loads((Path(run) / "predeclared.json").read_text()).get(key)
    except (OSError, ValueError):
        return None


def replay_count(run, counterexample):
    rows, _ = _ledger(run)
    want = counterexample["scenario"]
    for r in rows:
        if ({"fault": r.get("fault"), "load": r.get("load"), "jitter_us": r.get("jitter_us")} != want
                or r.get("limits_sha256") != counterexample["limits_sha256"]
                or r.get("rules_sha256") != counterexample["rules_sha256"]):
            raise ValueError("Replay ledger holds a different scenario, rules file or limits")
    rule = counterexample["rule"]
    buggy = [r for r in rows if r.get("build") == counterexample["planted_build"]]
    fixed = [r for r in rows if r.get("build") == counterexample["candidate_build"]]
    if not buggy:
        raise ValueError("Replay ledger has no buggy trials")
    return {"buggy_fail": sum(r.get(rule) == "FAIL" for r in buggy), "buggy_total": len(buggy),
            "fixed_pass": sum(r.get(rule) == "PASS" for r in fixed), "fixed_total": len(fixed)}


def repeat_cases(scenario, n):
    return [(scenario["fault"], scenario["load"], scenario["jitter_us"])] * n


def build_timeline(counterexample, replay):
    fmt, name = counterexample.get("adapter_format", "recorder_csv"), counterexample.get("adapter_file", "motor.csv")
    return {"counterexample": counterexample, "buggy": load_trial(counterexample["buggy_trial"], fmt, name),
            "fixed": load_trial(counterexample["fixed_trial"], fmt, name), "replay": replay,
            "limit_ms": float(counterexample["limit_ms"]), "rule": counterexample["rule"],
            "rule_kind": counterexample.get("rule_kind", "stop_within"),
            "limits_sha256": counterexample["limits_sha256"], "rules_sha256": counterexample["rules_sha256"],
            "adapter_level": counterexample["adapter_level"]}


def caption(data):
    b, f, r = data["buggy"], data["fixed"], data["replay"]
    s = data["counterexample"]["scenario"]
    return "\n".join([
        f"Scenario: fault {s['fault']}, load {s['load']}, jitter {s['jitter_us']} us (seed {data['counterexample'].get('seed')}).",
        f"Planted-bug build {data['counterexample']['planted_build']}: safe state observed {b['stop_ms']:.2f} ms after fault onset; "
        f"the {data['rule']} limit is {data['limit_ms']:g} ms"
        + (" (the earliest allowed time)." if data.get("rule_kind") == "stop_not_before" else "."),
        f"Candidate build {data['counterexample']['candidate_build']}: safe state observed {f['stop_ms']:.2f} ms after fault onset.",
        f"Replay: {r['buggy_fail']} of {r['buggy_total']} planted-bug replays failed {data['rule']}; "
        f"{r['fixed_pass']} of {r['fixed_total']} candidate replays passed {data['rule']}. "
        f"These are counts of the replays run, nothing more.",
    ])


def _span(data):
    xs = [data[k]["stop_ms"] for k in ("buggy", "fixed")]
    return -120.0, max(xs + [data["limit_ms"]]) * 1.15


def _panel(trial, title, lo, hi, y, limit, rule, width=900, left=70):
    sx = lambda ms: left + (ms - lo) / (hi - lo) * (width - left - 20)
    e = html.escape
    out = [f'<text x="{left}" y="{y - 38}" font-size="14" font-weight="bold">{e(title)}</text>',
           f'<line x1="{left}" y1="{y + 25}" x2="{width - 20}" y2="{y + 25}" stroke="#888"/>']
    for ms in range(int(lo // 20 * 20), int(hi) + 1, 20):
        if lo <= ms <= hi:
            out.append(f'<text x="{sx(ms):.1f}" y="{y + 40}" font-size="10" text-anchor="middle">{ms}</text>')
    for c in trial["commands_ms"]:
        if lo <= c <= hi:
            out.append(f'<line x1="{sx(c):.1f}" y1="{y + 10}" x2="{sx(c):.1f}" y2="{y + 25}" stroke="#2a7"/>')
    out.append(f'<line x1="{sx(limit):.1f}" y1="{y - 25}" x2="{sx(limit):.1f}" y2="{y + 25}" stroke="#c60" stroke-dasharray="4 3"/>')
    out.append(f'<text x="{sx(limit):.1f}" y="{y - 28}" font-size="10" fill="#c60" text-anchor="middle">{e(rule)} limit {limit:g} ms</text>')
    out.append(f'<line x1="{sx(0):.1f}" y1="{y - 25}" x2="{sx(0):.1f}" y2="{y + 25}" stroke="#d22" stroke-width="2"/>')
    out.append(f'<text x="{sx(0):.1f}" y="{y - 28}" font-size="10" fill="#d22" text-anchor="middle">fault onset</text>')
    if trial["marker_ms"] is not None:
        out.append(f'<text x="{sx(trial["marker_ms"]) + 4:.1f}" y="{y - 12}" font-size="10">injector marker</text>')
        out.append(f'<circle cx="{sx(trial["marker_ms"]):.1f}" cy="{y - 6}" r="3" fill="#555"/>')
    if trial["actuator_ms"] is not None:
        out.append(f'<circle cx="{sx(trial["actuator_ms"]):.1f}" cy="{y + 5}" r="4" fill="#27c"/>'
                   f'<text x="{sx(trial["actuator_ms"]):.1f}" y="{y + 56}" font-size="10" fill="#27c" text-anchor="middle">actuator latch</text>')
    out.append(f'<rect x="{sx(trial["stop_ms"]) - 4:.1f}" y="{y - 10}" width="8" height="30" fill="#000"/>'
               f'<text x="{sx(trial["stop_ms"]):.1f}" y="{y - 14}" font-size="11" font-weight="bold" text-anchor="middle">safe state</text>'
               f'<text x="{sx(trial["stop_ms"]):.1f}" y="{y + 56}" font-size="10" text-anchor="middle">{trial["stop_ms"]:.2f} ms</text>')
    return out


def render_html(data):
    lo, hi = _span(data)
    r = data["replay"]
    body = [f'<svg viewBox="0 0 900 330" width="900" height="330" font-family="sans-serif">',
            '<text x="70" y="22" font-size="16" font-weight="bold">Counterexample timeline (time in ms relative to fault onset)</text>']
    cx = data["counterexample"]
    body += _panel(data["buggy"], f"{cx['planted_build']} (planted bug)", lo, hi, 105, data["limit_ms"], data["rule"])
    body += _panel(data["fixed"], f"{cx['candidate_build']} (candidate)", lo, hi, 235, data["limit_ms"], data["rule"])
    body.append("</svg>")
    lines = "".join(f"<p>{html.escape(line)}</p>" for line in caption(data).splitlines())
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>ChaosLab counterexample timeline</title>"
            f"<style>body{{font-family:sans-serif;max-width:940px;margin:1em auto}}p{{margin:.3em 0}}</style></head><body>"
            f"<h2>Replay: {r['buggy_fail']} of {r['buggy_total']} planted-bug replays failed {html.escape(data['rule'])}</h2>{''.join(body)}{lines}"
            f"<p>Green ticks are command arrivals where the target records them; the black bar is the safe-state event. "
            f"Rules file sha256 {html.escape(str(data['rules_sha256'])[:12])}, adapter level {data['adapter_level']}."
            + (f" Limits sha256 {html.escape(data['limits_sha256'][:12])}." if data["limits_sha256"] else "") +
            f" Built from raw trial logs; QEMU/KVM timing, not real hardware.</p></body></html>")


def render_png(data, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    lo, hi = _span(data)
    fig, axes = plt.subplots(2, 1, figsize=(11, 5.6), sharex=True)
    cx = data["counterexample"]
    for ax, key, title in ((axes[0], "buggy", f"{cx['planted_build']} (planted bug)"),
                           (axes[1], "fixed", f"{cx['candidate_build']} (candidate)")):
        t = data[key]
        ax.vlines([c for c in t["commands_ms"] if lo <= c <= hi], 0, 0.5, colors="#2a7", linewidth=1, label="command arrival")
        ax.axvline(0, color="#d22", linewidth=2, label="fault onset")
        ax.axvline(data["limit_ms"], color="#c60", linestyle="--", label=f"{data['rule']} limit {data['limit_ms']:g} ms")
        if t["marker_ms"] is not None:
            ax.plot([t["marker_ms"]], [0.75], "o", color="#555", label="injector marker")
        if t["actuator_ms"] is not None:
            ax.plot([t["actuator_ms"]], [0.25], "o", color="#27c", label="actuator latch")
        ax.axvline(t["stop_ms"], color="black", linewidth=5, label="safe state")
        ax.text(t["stop_ms"], 1.02, f"safe state {t['stop_ms']:.2f} ms", ha="center", fontsize=9, fontweight="bold")
        ax.set_title(title, loc="left", fontsize=11)
        ax.set_yticks([])
        ax.set_xlim(lo, hi)
    axes[0].legend(loc="upper left", fontsize=7, ncol=3)
    axes[1].set_xlabel("ms relative to fault onset")
    r = data["replay"]
    fig.suptitle(f"Counterexample: replay {r['buggy_fail']} of {r['buggy_total']} planted-bug replays failed {data['rule']}; "
                 f"candidate passed {r['fixed_pass']} of {r['fixed_total']}", fontsize=11)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
