"""Summarize completed ChaosLab matrix runs and render their rule measurements."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

import analyze
from matrix import LOADS, R2_LIMIT_NS, evaluate


def read_batch(path):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError(f"No completed trial rows in {path}")
    builds = {row["build"] for row in rows}
    if len(builds) != 1:
        raise ValueError(f"Expected one build in {path}")
    for row in rows:
        if "stops_before_arming" in row or row["R1"] == "ERROR":
            continue
        trial = path.parent / f'{int(row["scenario_id"]):03d}'
        trace = trial / "motor.csv"
        terminal = trial / "terminal.log"
        if trace.is_file() and terminal.is_file():
            raw = evaluate(trace.read_text(), terminal.read_text(), LOADS[row["load"]][1])
            row.update({key: raw[key] for key in
                        ("prefault_stops", "preload_stops", "max_prefault_stop_age_ms",
                         "stops_before_arming", "stops_during_arming")})
    manifest = path.with_name("campaign.json")
    requested = json.loads(manifest.read_text()).get("requested_trials") if manifest.exists() else None
    return f"{builds.pop()} ({path.parent.name})", rows, requested


def measurements(rows, rule, field):
    return [(int(row["scenario_id"]), float(row[field]), row[rule]) for row in rows
            if row[rule] in ("PASS", "FAIL") and row[field]]


def describe(values):
    if not values:
        return "No recorded numeric measurement."
    ordered = sorted(values)
    return (f"Min {ordered[0]:.3f} ms, median {analyze.pct(ordered, 50):.3f} ms, "
            f"p95 {analyze.pct(ordered, 95):.3f} ms, p99 {analyze.pct(ordered, 99):.3f} ms, "
            f"max {ordered[-1]:.3f} ms.")


def write_report(batches, output):
    with (output / "report.md").open("w") as report:
        report.write("# ChaosLab matrix results\n\n"
                     "Measurements use the QNX guest's monotonic clock. "
                     "The verdicts describe the trials listed here.\n\n")
        for name, rows, requested in batches:
            count = f"{len(rows)} of {requested}" if requested is not None else str(len(rows))
            print(f"## {name}\n\nCompleted trial rows total {count}.\n", file=report)
            print("| Load | Trials | R1 within / beyond / invalid / error | R2 within / beyond / error / N/A |\n"
                  "|---|---:|---|---|", file=report)
            for load in LOADS:
                subset = [row for row in rows if row["load"] == load]
                r1 = Counter(row["R1"] for row in subset)
                r2 = Counter(row["R2"] for row in subset)
                left = " / ".join(str(r1[key]) for key in ("PASS", "FAIL", "INVALID", "ERROR"))
                right = " / ".join(str(r2[key]) for key in ("PASS", "FAIL", "ERROR", "N/A"))
                print(f"| {load} | {len(subset)} | {left} | {right} |", file=report)
            r1_vals = [v for _, v, _ in measurements(rows, "R1", "stop_latency_ms")]
            r2_vals = [v for _, v, _ in measurements(rows, "R2", "max_tick_late_ms")]
            print("\n**Fault to STOP.**", describe(r1_vals), file=report)
            print("\n**Worst tick per loaded trial.**", describe(r2_vals), file=report)
            before_fault = [row for row in rows if row.get("prefault_stops") not in ("", None)]
            before_load = [row for row in rows if row.get("preload_stops") not in ("", None)]
            ages = [float(row["max_prefault_stop_age_ms"]) for row in before_fault
                    if row.get("max_prefault_stop_age_ms") not in ("", None)]
            if before_fault:
                events = sum(int(row["prefault_stops"]) > 0 for row in before_fault)
                print(f"\n**Pre-fault STOP.** {events} of {len(before_fault)} observable trials.",
                      file=report)
                if ages:
                    print(f"Longest last-command-to-STOP interval was {max(ages):.3f} ms.",
                          file=report)
            if before_load:
                events = sum(int(row["preload_stops"]) > 0 for row in before_load)
                print(f"\n**Pre-load STOP.** {events} of {len(before_load)} observable loaded trials.",
                      file=report)
                if all(row.get("stops_before_arming") not in ("", None) for row in before_load):
                    before = sum(int(row["stops_before_arming"]) > 0 for row in before_load)
                    during = sum(int(row["stops_during_arming"]) > 0 for row in before_load)
                    print(f"{before} trials recorded STOPs before arming and "
                          f"{during} recorded STOPs during arming.", file=report)
            for rule in ("R1", "R2"):
                first = next((row for row in rows if row[rule] == "FAIL"), None)
                if first:
                    print(f"\nFirst {rule} failure at scenario {first['scenario_id']} "
                          f"({first['fault']}, {first['load']}, {first['jitter_us']} µs).", file=report)
            print(file=report)


def chart(batches, output, rule, field, limit, ylabel, filename):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    fig, axes = plt.subplots(len(batches), 1, figsize=(9, 3 * len(batches)), squeeze=False)
    for axis, (name, rows, _) in zip(axes[:, 0], batches):
        points = measurements(rows, rule, field)
        for verdict, color in (("PASS", "#146d92"), ("FAIL", "#a53027")):
            series = [(index, value) for index, value, status in points if status == verdict]
            if series:
                x, y = zip(*series)
                label = "Within limit" if verdict == "PASS" else "Beyond limit"
                axis.scatter(x, y, s=22, label=label, color=color)
        axis.axhline(limit, linestyle="--", color="#333333", label=f"{limit:g} ms limit")
        axis.set(title=name, xlabel="Scenario", ylabel=ylabel)
        axis.grid(alpha=0.2)
        axis.legend(loc="best")
    fig.tight_layout()
    fig.savefig(output / filename, dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    batches = [read_batch(path) for path in args.results]
    args.out.mkdir(parents=True, exist_ok=False)
    write_report(batches, args.out)
    chart(batches, args.out, "R1", "stop_latency_ms", analyze.LIMIT_MS,
          "Fault to STOP (ms)", "stop_latency.png")
    chart(batches, args.out, "R2", "max_tick_late_ms", R2_LIMIT_NS / 1e6,
          "Worst tick lateness (ms)", "watchdog_lateness.png")


if __name__ == "__main__":
    main()
