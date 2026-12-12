"""Align QNX scheduler transitions to watchdog wake-ups using trace anchors."""

import argparse
import csv
import re
from pathlib import Path

from limits import R2_NS

ANCHOR = re.compile(r'^t:0x([a-f0-9]+) CPU:(\d+).*CHAOSLAB_WAKE pid=(\d+) wake_ns=(\d+)')
THREAD = re.compile(r'^t:0x([a-f0-9]+) CPU:(\d+) THREAD\s+:(\w+)\s+pid:(\d+) tid:(\d+)')
TIMER = re.compile(r'^t:0x([a-f0-9]+) CPU:\d+ SYSTEM\s+:TIMER\s+pid:(\d+) tid:(\d+) timer_id:(-?\d+)\b')


def stages(deadline, wake, expiries, states, uncertainty):
    """Require one expiry/ready/dispatch chain in the measured late interval."""
    timers = [t for t in expiries if deadline - uncertainty <= t <= wake + uncertainty]
    if len(timers) != 1:
        return None
    expiry = timers[0]
    events = [(t, state) for t, _, state in states if expiry <= t <= wake + uncertainty]
    if not events or events[0][1] != "THREADY":
        return None
    ready = events[0][0]
    if len(events) < 2 or events[1][1] != "THRUNNING":
        return None
    running = events[1][0]
    return expiry - deadline, ready - expiry, running - ready, wake - running


def read_motor(path):
    wakes = {}
    anchors = {}
    stops = []
    latest = None
    with path.open(newline="") as stream:
        for row in csv.DictReader(stream):
            timestamp = int(row["t_ns"])
            if row["event"] == "TICK_LATE":
                latest = timestamp
                wakes[timestamp] = int(row["b"])
            elif row["event"] == "TRACE_ANCHOR":
                if latest is None or latest in anchors:
                    raise ValueError("Unexpected anchor row order")
                anchors[latest] = (timestamp, int(row["b"]))
            elif row["event"] == "STOP":
                stops.append(timestamp)
    return wakes, anchors, stops


def check_trial(directory, limit_ns):
    wakes, intervals, stops = read_motor(directory / "motor.csv")
    terminal = (directory / "terminal.log").read_text()
    motor_pid = int(re.search(r"^motor_pid=(\d+)", terminal, re.MULTILINE)[1])
    pulse_timer = re.search(r"^motor watchdog timer: pulse id=(\d+)$", terminal, re.MULTILINE)
    load = [(int(start), int(end)) for start, end in
            re.findall(r"start_ns=(\d+) end_ns=(\d+)", terminal)]
    fault = int(re.search(r"\bt0=(\d+)", terminal)[1])
    stop = min((timestamp for timestamp in stops if timestamp >= fault), default=None)
    observed = {}
    states = []
    expiries = []
    frequency = None
    with (directory / "scheduler.txt").open() as stream:
        for line in stream:
            if "TRACE_CYCLES_PER_SEC::" in line:
                frequency = int(line.rsplit("::", 1)[1])
            if match := ANCHOR.match(line):
                cycles, cpu, pid, wake = match.groups()
                if int(pid) == motor_pid:
                    observed[int(wake)] = (int(cycles, 16), int(cpu))
            if match := THREAD.match(line):
                cycles, cpu, state, pid, tid = match.groups()
                if int(pid) == motor_pid and int(tid) == 2:
                    states.append((int(cycles, 16), int(cpu), state))
            if match := TIMER.match(line):
                cycles, pid, tid, timer = match.groups()
                matches_timer = (timer == pulse_timer[1] if pulse_timer else
                                 timer == "-1" and tid == "2")
                if int(pid) == motor_pid and matches_timer:
                    expiries.append(int(cycles, 16))
    if not frequency or not states or not observed:
        raise ValueError("Missing trace frequency, watchdog thread events, or trace anchors")
    if set(observed) != set(intervals):
        raise ValueError("Trace and motor anchor sets differ")

    def cycle_ns(cycles):
        return cycles * 1_000_000_000 // frequency

    offsets = {}
    for wake, (cycles, cpu) in observed.items():
        before, after = intervals[wake]
        offsets[wake] = (before - cycle_ns(cycles), after - cycle_ns(cycles))
    lower = max(bounds[0] for bounds in offsets.values())
    upper = min(bounds[1] for bounds in offsets.values())
    print(f"{directory.name}: pid={motor_pid}, anchors={len(observed)}, "
          f"CPUs={sorted({cpu for _, cpu in observed.values()})}, "
          f"global offset bracket width={(upper - lower) / 1e3:.1f} µs, "
          f"pre-fault STOPs={sum(timestamp < fault for timestamp in stops)}")
    if upper < lower:
        raise ValueError("Trace anchors disagree with a common cycle-to-monotonic offset")
    offset = (lower + upper) // 2
    uncertainty = max(offset - lower, upper - offset) + 1
    states.sort()
    aligned_states = [(cycle_ns(c) + offset, cpu, state) for c, cpu, state in states]
    aligned_expiries = [cycle_ns(c) + offset for c in expiries]
    for wake, late in sorted(wakes.items()):
        if late <= limit_ns:
            continue
        if wake not in observed:
            raise ValueError("Late wake is missing its trace anchor")
        deadline = wake - late
        transitions = [(cycle_ns(cycles) + offset, state, cpu) for cycles, cpu, state in states
                       if deadline - 3_000_000 <= cycle_ns(cycles) + offset <= wake + 500_000]
        in_load = bool(load and max(start for start, _ in load) <= wake
                       and deadline <= min(end for _, end in load))
        relative_stop = f", wake relative to post-fault STOP={(wake-stop)/1e6:+.3f} ms" if stop else ""
        print(f"  deadline={deadline} wake={wake} late={late/1e6:.3f} ms, "
              f"load overlap={in_load}{relative_stop}")
        decomposition = stages(deadline, wake, aligned_expiries, aligned_states, uncertainty)
        if decomposition is None:
            print("    Decomposition unavailable: expiry/READY/RUNNING match missing or ambiguous.")
        else:
            timer_wait, ready_wait, dispatch_wait, sample_wait = decomposition
            print(f"    deadline→expiry {timer_wait/1e6:.3f} ms; expiry→READY {ready_wait/1e6:.3f} ms; "
                  f"READY→RUNNING {dispatch_wait/1e6:.3f} ms; RUNNING→sample {sample_wait/1e6:.3f} ms "
                  f"(clock bracket ±{uncertainty/1e6:.3f} ms on first/last terms; "
                  "middle terms share trace cycles).")
        for timestamp, state, cpu in transitions:
            print(f"    deadline{(timestamp-deadline)/1e6:+.3f} ms {state} CPU {cpu}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", nargs="+", type=Path)
    args = parser.parse_args()
    for trial in args.trials:
        check_trial(trial, R2_NS)


if __name__ == "__main__":
    main()
