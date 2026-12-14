"""README figures, drawn straight from the saved ledgers as plain SVG (no plotting library, so CI and any reader can rebuild them).
`python3 host/figures.py` rewrites docs/figures/*.svg and docs/figures/figure_data.json; the numbers in the pictures are the numbers in
that JSON file, which come only from the ledgers named in it. A trial counts as failed when any rule field says FAIL; trials with an
unknown or missing verdict count as inconclusive, never as passed. Nothing here produces or changes a verdict."""
import gzip
import html
import json
import math
import sys
from pathlib import Path

from intervals import cp_lower, cp_upper

RULE_FIELDS = ("stop", "no_false_trip", "R1", "R2", "actuator_R1")
LIMIT_MS = 50.0          # the declared stop interval of both targets (rules files and spec/limits.toml)

# label, environment, ledger path, planted-bug build, fixed build, short note shown in the figure
RUNS = (
    ("heater soak 1", "VM", "evidence/soak/results.jsonl.gz", "guard_slow", "guard_fast", ""),
    ("heater repeat A", "VM", "evidence/soak/repeat_a_results.jsonl.gz", "guard_slow", "guard_fast", ""),
    ("heater level 0", "VM", "evidence/robustness/level0_exit/results.jsonl.gz", "guard_slow", "guard_fast", "process-exit watcher"),
    ("nav/motor", "VM", "evidence/navmotor_repeat/results.jsonl.gz", "motor_buggy", "motor_fixed", ""),
    ("heater run 1", "real PC", "evidence/hardware/hp_runs/h1/results.jsonl", "guard_slow", "guard_fast", "beat file on USB stick"),
    ("heater run 2", "real PC", "evidence/hardware/hp_runs/h1_repeat/results.jsonl", "guard_slow", "guard_fast", "beat file on USB stick"),
    ("heater, stall log", "real PC", "evidence/hardware/hp_runs/h1_stall_diagnostic/results.jsonl", "guard_slow", "guard_fast", "beat file on USB stick"),
    ("heater, memory 1", "real PC", "evidence/hardware/hp_runs/h1_shm_diagnostic/results.jsonl", "guard_slow", "guard_fast", "beat file in memory"),
    ("heater, memory 2", "real PC", "evidence/hardware/hp_runs/h1_shm_diagnostic_2/results.jsonl", "guard_slow", "guard_fast", "beat file in memory"),
    ("heater, memory 3", "real PC", "evidence/hardware/hp_runs/h1_shm_diagnostic_3/results.jsonl", "guard_slow", "guard_fast", "beat file in memory"),
    ("nav/motor", "real PC", "evidence/hardware/hp_runs/navmotor/results.jsonl", "motor_buggy", "motor_fixed", ""),
)
COLORS = {"VM": "#3b6ea8", "real PC": "#c8641e"}


class FigureError(ValueError):
    pass


def _rows(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    rows = []
    with opener(path, "rt") as stream:
        for number, line in enumerate(stream, 1):
            try:
                rows.append(json.loads(line))
            except ValueError as error:
                raise FigureError(f"{path}: line {number} is not JSON: {error}") from error
    return rows


def counts(path):
    out = {}
    for row in _rows(path):
        c = out.setdefault(row["build"], dict(n=0, failed=0, inconclusive=0))
        verdicts = [row[f] for f in RULE_FIELDS if f in row]
        c["n"] += 1
        c["failed"] += any(v == "FAIL" for v in verdicts)
        c["inconclusive"] += any(v not in ("PASS", "FAIL", "N/A") for v in verdicts)
    return out


def latencies(path, build):
    return [round(r["stop_latency_ms"], 3) for r in _rows(path)
            if r["build"] == build and isinstance(r.get("stop_latency_ms"), (int, float)) and not isinstance(r.get("stop_latency_ms"), bool)]


def build_data(root):
    root = Path(root)
    runs, lat = [], {}
    for label, env, rel, planted, fixed, note in RUNS:
        c = counts(root / rel)
        for need in (planted, fixed):
            if need not in c:
                raise FigureError(f"{rel}: no trials for build {need}")
        runs.append(dict(label=label, environment=env, ledger=rel, note=note, planted=dict(build=planted, **c[planted]),
                         fixed=dict(build=fixed, **c[fixed])))
        lat[f"{env}: {label}"] = {"planted": latencies(root / rel, planted), "fixed": latencies(root / rel, fixed)}
    for run in runs:
        for side in ("planted", "fixed"):
            run[side]["upper95"] = round(cp_upper(run[side]["failed"], run[side]["n"]), 4)
            run[side]["lower95"] = round(cp_lower(run[side]["failed"], run[side]["n"]), 4)
    return dict(limit_ms=LIMIT_MS, runs=runs, latencies=lat)


def _head(width, height, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
            f'font-family="sans-serif" font-size="12"><title>{html.escape(title)}</title><rect width="100%" height="100%" fill="#ffffff"/>')


def _t(x, y, text, size=12, anchor="start", fill="#222", weight="normal"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" fill="{fill}" font-weight="{weight}">'
            f'{html.escape(str(text))}</text>')


def failures_by_run(data):
    runs = data["runs"]
    left, row_h, top = 190, 30, 92
    width, height = 940, top + row_h * len(runs) + 70
    plot = 250
    out = [_head(width, height, "Trials with a failure, per run"),
           _t(16, 24, "Fixed build: trials with a FAIL, and planted bug: trials where it was caught", 15, weight="bold"),
           _t(16, 44, "Left bar: failed trials of the fixed build (whisker: 95% upper bound). Right bar: planted bug caught (whisker: 95% lower bound).", 11),
           _t(16, 60, "Every run shows its sample size. Blue = virtual machine (QEMU/KVM), orange = real PC. A bar of zero is not proof of zero.", 11)]
    x1, x2 = left, left + plot + 110
    out.append(_t(x1, top - 10, "fixed build failed: 0% .. 40%", 11, fill="#555"))
    out.append(_t(x2, top - 10, "planted bug caught: 0% .. 100%", 11, fill="#555"))
    for i, run in enumerate(runs):
        y = top + i * row_h
        color = COLORS[run["environment"]]
        fx, pl = run["fixed"], run["planted"]
        out.append(_t(16, y + 15, f"{run['environment']}: {run['label']}", 12))
        if run["note"]:
            out.append(_t(16, y + 27, run["note"], 10, fill="#777"))
        scale = plot / 0.40
        bar = min(fx["failed"] / fx["n"], 0.40) * scale
        out.append(f'<rect x="{x1}" y="{y + 4}" width="{max(bar, 0):.1f}" height="14" fill="{color}"/>')
        out.append(f'<line x1="{x1}" y1="{y + 2}" x2="{x1}" y2="{y + 20}" stroke="#333"/>')
        up = min(fx["upper95"], 0.40) * scale
        out.append(f'<line x1="{x1 + bar:.1f}" y1="{y + 11}" x2="{x1 + up:.1f}" y2="{y + 11}" stroke="#333"/>')
        out.append(_t(x1 + plot + 8, y + 15, f"{fx['failed']} of {fx['n']}", 12, weight="bold" if fx["failed"] else "normal"))
        scale2 = plot / 1.0
        out.append(f'<rect x="{x2}" y="{y + 4}" width="{pl["failed"] / pl["n"] * scale2:.1f}" height="14" fill="{color}" opacity="0.55"/>')
        out.append(f'<line x1="{x2 + pl["lower95"] * scale2:.1f}" y1="{y + 11}" x2="{x2 + pl["failed"] / pl["n"] * scale2:.1f}" y2="{y + 11}" stroke="#333"/>')
        out.append(_t(x2 + plot + 8, y + 15, f"{pl['failed']} of {pl['n']}", 12))
    out.append(_t(16, height - 30, "Source: the saved ledgers named in docs/figures/figure_data.json. A trial is failed if any rule field is FAIL;", 10, fill="#555"))
    out.append(_t(16, height - 16, "errored or unknown trials are counted separately (see that file) and never as passes. VM timing and real-PC timing differ.", 10, fill="#555"))
    out.append("</svg>")
    return "".join(out)


def stop_latency(data):
    items = list(data["latencies"].items())
    row_h, top, left = 36, 78, 220
    width, height = 940, top + row_h * len(items) + 70
    lo, hi = 1.0, 3000.0
    span = width - left - 40

    def xpos(v):
        v = max(v, lo)
        return left + (math.log10(v) - math.log10(lo)) / (math.log10(hi) - math.log10(lo)) * span

    out = [_head(width, height, "Stop latency per trial"),
           _t(16, 24, "Time from the fault to the safe state, per trial (log scale)", 15, weight="bold"),
           _t(16, 44, "Each dot is one trial. Upper dots: planted-bug build. Lower dots: fixed build. Dashed line: the declared 50 ms limit.", 11),
           _t(16, 60, "Late outliers are shown, not trimmed. Blue = virtual machine, orange = real PC.", 11)]
    for tick in (1, 10, 100, 1000):
        out.append(f'<line x1="{xpos(tick):.1f}" y1="{top - 6}" x2="{xpos(tick):.1f}" y2="{top + row_h * len(items)}" stroke="#ddd"/>')
        out.append(_t(xpos(tick), top - 10, f"{tick} ms", 10, anchor="middle", fill="#555"))
    lx = xpos(data["limit_ms"])
    out.append(f'<line x1="{lx:.1f}" y1="{top - 6}" x2="{lx:.1f}" y2="{top + row_h * len(items)}" stroke="#b00020" stroke-dasharray="5,4" stroke-width="1.5"/>')
    out.append(_t(lx + 4, top + row_h * len(items) + 14, "50 ms limit", 11, fill="#b00020"))
    for i, (name, sides) in enumerate(items):
        y = top + i * row_h
        color = COLORS["VM" if name.startswith("VM") else "real PC"]
        out.append(_t(16, y + 20, name, 12))
        for side, dy in (("planted", 9), ("fixed", 24)):
            for j, v in enumerate(sides[side]):
                jitter = ((j * 7) % 5) - 2
                over = v > data["limit_ms"]
                fill = "#b00020" if (side == "fixed" and over) else color
                out.append(f'<circle cx="{xpos(v):.1f}" cy="{y + dy + jitter:.1f}" r="2" fill="{fill}" opacity="{0.9 if (over or side == "fixed") else 0.45}"/>')
    out.append(_t(16, height - 30, "Fixed-build dots right of the line are trials that exceeded the limit (red). Only trials with a recorded latency are drawn;", 10, fill="#555"))
    out.append(_t(16, height - 16, "trials with no stop recorded (errors) are counted in figure_data.json, not drawn. Source: the ledgers in that file.", 10, fill="#555"))
    out.append("</svg>")
    return "".join(out)


def how_it_works(data):
    boxes = [("rules file", "target, faults,\nlimits (TOML)"), ("QNX run", "built with qcc, run on a\nreal QNX 8.0 target"),
             ("raw logs", "every trial kept,\nerrors counted"), ("verdict", "PASS / FAIL /\nINCONCLUSIVE")]
    width, height = 940, 190
    out = [_head(width, height, "How a ChaosLab verdict is made"), _t(16, 24, "How a verdict is made", 15, weight="bold")]
    bw, gap, x = 190, 52, 16
    for i, (title, sub) in enumerate(boxes):
        out.append(f'<rect x="{x}" y="50" width="{bw}" height="84" rx="8" fill="#eef3f9" stroke="#3b6ea8"/>')
        out.append(_t(x + bw / 2, 80, title, 15, anchor="middle", weight="bold"))
        for k, line in enumerate(sub.split("\n")):
            out.append(_t(x + bw / 2, 100 + k * 15, line, 11, anchor="middle", fill="#444"))
        if i < len(boxes) - 1:
            ax = x + bw
            out.append(f'<line x1="{ax}" y1="92" x2="{ax + gap - 8}" y2="92" stroke="#333" stroke-width="1.5"/>')
            out.append(f'<polygon points="{ax + gap - 8},87 {ax + gap},92 {ax + gap - 8},97" fill="#333"/>')
        x += bw + gap
    out.append(_t(16, 160, "The verdict is derived again from the raw logs by a separate checker; missing data gives INCONCLUSIVE, never PASS.", 11, fill="#555"))
    out.append(_t(16, 176, "PASS means no violation was seen in the trials run. ChaosLab is not a certified tool.", 11, fill="#555"))
    out.append("</svg>")
    return "".join(out)


def render_all(data):
    return {"failures_by_run.svg": failures_by_run(data) + "\n", "stop_latency.svg": stop_latency(data) + "\n",
            "how_it_works.svg": how_it_works(data) + "\n"}


def main(argv):
    root = Path(__file__).resolve().parents[1]
    out = root / "docs" / "figures"
    out.mkdir(parents=True, exist_ok=True)
    data = build_data(root)
    (out / "figure_data.json").write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    for name, svg in render_all(data).items():
        (out / name).write_text(svg)
    print(f"wrote {len(render_all(data)) + 1} files in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
