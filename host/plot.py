#!/usr/bin/env python3
"""Make the main graph: stop latency per scenario, buggy vs fixed, with the 50 ms limit.
Needs matplotlib:  sudo apt install -y python3-matplotlib
Run after both harness runs:  python3 host/plot.py"""
import csv
import sys
from pathlib import Path

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:
    sys.exit("matplotlib is missing. Run: sudo apt install -y python3-matplotlib")

from limits import R1_MS as LIMIT
res = Path("results")
fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
for ax, build, color in zip(axes, ["motor_buggy", "motor_fixed"], ["tab:red", "tab:green"]):
    p = res / f"results_{build}.csv"
    if not p.exists():
        ax.set_title(f"{build}: no data"); continue
    rows = [r for r in csv.DictReader(open(p)) if r["stop_latency_ms"]]
    for fault, marker in (("kill", "o"), ("freeze", "s")):
        xs = [int(r["scenario_id"]) for r in rows if r["fault"] == fault]
        ys = [float(r["stop_latency_ms"]) for r in rows if r["fault"] == fault]
        ax.scatter(xs, ys, marker=marker, color=color, alpha=0.8, label=fault)
    ax.axhline(LIMIT, color="black", linestyle="--", label=f"limit {LIMIT:.0f} ms")
    ax.set_title(build); ax.set_xlabel("scenario"); ax.grid(alpha=0.3); ax.legend()
axes[0].set_ylabel("time until motor stopped (ms)")
fig.suptitle("ChaosLab: time from fault to motor STOP (QNX 8.0 in QEMU)")
fig.tight_layout()
out = res / "stop_latency.png"
fig.savefig(out, dpi=150)
print("saved", out)
