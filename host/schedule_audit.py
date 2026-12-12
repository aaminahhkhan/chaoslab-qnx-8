"""Project target events onto bounded WSL monotonic windows and summarize QEMU thread counters."""

import argparse
from bisect import bisect_left, bisect_right
import csv
import json
from pathlib import Path

from trace_watchdog import check_trial
from limits import R2_NS


def read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def inspect_trial(root, trial, record):
    host = root / f"{trial}-host"
    guest = root / trial
    clock = read_csv(host / "clock.csv")
    if not {"before", "after"} <= {row["phase"] for row in clock}:
        raise ValueError(f"{trial}: need probes on both sides of the replay")
    probes = [(int(row["guest_ns"]), int(row["host_before_ns"]), int(row["host_after_ns"]))
              for row in clock]
    guest_times = [probe[0] for probe in probes]
    if guest_times != sorted(guest_times):
        raise ValueError(f"{trial}: guest clock probes moved backward")

    def host_window(guest_ns):
        # Earlier and later guest replies bound this event by ordering alone.
        before = bisect_right(guest_times, guest_ns) - 1
        after = bisect_left(guest_times, guest_ns)
        if before < 0 or after >= len(probes):
            raise ValueError(f"{trial}: no host probes bracketing {guest_ns}")
        return probes[before][1], probes[after][2]

    first, last = probes[1], probes[-1]
    guest_span = last[0] - first[0]
    low_host_span, high_host_span = last[1] - first[2], last[2] - first[1]
    print(f"{trial}: {len(probes)} probes, guest/WSL elapsed-time ratio "
          f"{guest_span/high_host_span:.5f}–{guest_span/low_host_span:.5f}")
    attributed = True
    try:
        check_trial(guest, R2_NS)
    except ValueError as error:
        attributed = False
        print(f"  Guest trace attribution unavailable: {error}")
        print("  Host windows below use only ordered clock probes.")

    tasks = {}
    for row in read_csv(host / "schedstat.csv"):
        tasks.setdefault(int(row["tid"]), []).append((
            int(row["before_ns"]), int(row["after_ns"]), int(row["runtime_ns"]),
            int(row["runqueue_ns"]), int(row["slices"]), row["state"],
        ))
    for tid, samples in sorted(tasks.items()):
        largest_wait = max((b[3] - a[3] for a, b in zip(samples, samples[1:])), default=0)
        sample_gap = max((b[0] - a[0] for a, b in zip(samples, samples[1:])), default=0)
        print(f"  TID {tid}: largest observed queue-counter increase {largest_wait/1e6:.3f} ms, "
              f"largest sample interval {sample_gap/1e6:.3f} ms")
    events = [(int(row["t_ns"]), row["event"], int(row["a"]), int(row["b"]))
              for row in read_csv(guest / "motor.csv")]
    fault = next(b for _, event, a, b in events if event == "MARKER" and a == 1)
    previous = [(t, b) for t, event, _, b in events if event == "STOP" and t < fault]
    ticks = [(t, b) for t, event, _, b in events if event == "TICK_LATE"]
    longest_tick = max(ticks, key=lambda tick: tick[1])
    windows = [("worst watchdog deadline to wake", longest_tick[0] - longest_tick[1],
                longest_tick[0])]
    loaded_deadline = record.get("worst_tick_deadline_ns")
    loaded_wake = record.get("worst_tick_wake_ns")
    if loaded_deadline is not None and loaded_wake is not None:
        windows.insert(0, ("worst load-overlapping watchdog deadline to wake",
                           loaded_deadline, loaded_wake))
    if previous:
        stop, age = max(previous, key=lambda event: event[1])
        windows.append(("longest pre-fault last command to STOP", stop - age, stop))
    for label, start, end in windows:
        print(f"  {label}: {(end-start)/1e6:.3f} ms")
        start_lo, start_hi = host_window(start)
        end_lo, end_hi = host_window(end)
        print(f"    Host start and end uncertainty {(start_hi-start_lo)/1e6:.3f} ms, "
              f"{(end_hi-end_lo)/1e6:.3f} ms")
        covered = False
        for tid, samples in sorted(tasks.items()):
            core = [row for row in samples if row[0] >= start_hi and row[1] <= end_lo]
            nearby = [row for row in samples
                      if start_lo - 15_000_000 <= row[0] <= end_hi + 15_000_000]
            if len(core) < 2:
                continue
            covered = True
            first, last = core[0], core[-1]
            gap = max((b[0] - a[0] for a, b in zip(nearby, nearby[1:])), default=0)
            print(f"    TID {tid}: span {(last[1]-first[1])/1e6:.3f} ms, "
                  f"CPU {(last[2]-first[2])/1e6:.3f} ms, "
                  f"run queue {(last[3]-first[3])/1e6:.3f} ms, "
                  f"slices {last[4]-first[4]}, max nearby sample gap {gap/1e6:.3f} ms, "
                  f"sampled states {''.join(sorted({row[5] for row in core}))}")
        if not covered:
            print("    Fewer than two host samples definitely inside the clock-aligned window.")
    return attributed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    records = (args.capture / "results.jsonl").read_text().splitlines()
    complete = bool(records)
    for line in records:
        record = json.loads(line)
        if record["sampler_errors"]:
            raise ValueError(f'{record["trial"]}: {record["sampler_errors"]}')
        if record.get("error"):
            complete = False
            print(f'{record["trial"]}: capture error: {record["error"]}')
            continue
        complete &= inspect_trial(args.capture, record["trial"], record)
    return 0 if complete else 2


if __name__ == "__main__":
    raise SystemExit(main())
