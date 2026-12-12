"""Qualify every motor STOP and the independent actuator latch in a D7 trial."""
import csv
import io
import re

from dual_clock import ClockStamp, latency_bounds
from d1_cross_cpu import ALLOWANCE_NS


def single(pattern, text):
    found = re.findall(pattern, text, re.MULTILINE)
    if len(found) != 1:
        raise ValueError(f"Expected exactly one record matching {pattern}")
    return found[0]


def stop_bounds(csv_text, terminal):
    hz, *samples = map(int, single(r"^FAULT_CLOCK hz=(\d+) before=(\d+),(\d+),(\d+) after=(\d+),(\d+),(\d+)$", terminal))
    fault_before, fault_after = ClockStamp(*samples[:3]), ClockStamp(*samples[3:])
    if hz != int(single(r"^motor dual clock: cycles_per_sec=(\d+)$", terminal)):
        raise ValueError("Injector and motor frequencies disagree")
    owner, count, cause, latch_hz, before, cycles, after, observed = map(int, single(
        r"^ACTUATOR owner=(\d+) count=(\d+) cause=(\d+) hz=(\d+) before=(\d+) cycles=(\d+) after=(\d+) observed=(\d+)$",
        terminal))
    if (owner != int(single(r"^SUPERVISOR_READY pid=(\d+) chid=\d+$", terminal))
            or owner == int(single(r"^motor_pid=(\d+)$", terminal))
            or count != 1 or hz != latch_hz or not after <= observed or cause not in (1, 2, 3, 4)):
        raise ValueError("Independent actuator ownership, clock or latch data invalid")

    def bounds(stamp):
        if min(hz, stamp.cycles, fault_before.cycles, fault_after.cycles) <= 0:
            raise ValueError("Missing cycle timestamp")
        result = latency_bounds(fault_before, fault_after, stamp, hz)
        if max(map(abs, result["cycle_minus_mono_ns"])) > ALLOWANCE_NS:
            raise ValueError("Clock disagreement exceeds frozen D1 cross-vCPU allowance")
        return {**result, "stop_before_ns": stamp.before, "stop_cycles": stamp.cycles,
                "stop_after_ns": stamp.after}

    stops, cycle_rows, before_rows = {}, {}, {}
    for row in csv.DictReader(io.StringIO(csv_text)):
        table = {"STOP": stops, "STOP_CYCLES": cycle_rows, "STOP_MONO_BEFORE": before_rows}.get(row["event"])
        if table is None:
            continue
        timestamp = int(row["t_ns"])
        if timestamp in table:
            raise ValueError("Duplicate stop evidence")
        table[timestamp] = int(row["b"])
    if not stops or stops.keys() != cycle_rows.keys() or stops.keys() != before_rows.keys():
        raise ValueError("Unpaired stop-clock records")
    return {"motor": [bounds(ClockStamp(before_rows[t], cycle_rows[t], t)) for t in sorted(stops)],
            "actuator": bounds(ClockStamp(before, cycles, after)), "actuator_cause": cause,
            "actuator_observation_upper_ns": observed - fault_before.before}
