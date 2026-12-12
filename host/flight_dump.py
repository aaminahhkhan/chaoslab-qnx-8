"""Export an offline pre-STOP flight-recorder window from a QNX motor CSV."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

from limits import LIMITS_SHA256


def capture(rows, occurrence=1, seconds=10):
    if occurrence < 1 or seconds < 1:
        raise ValueError("Expected positive STOP occurrence and window")
    ordered = sorted(rows, key=lambda row: row["t_ns"])
    stops = [index for index, row in enumerate(ordered) if row["event"] == "STOP"]
    if occurrence > len(stops):
        raise ValueError("Requested STOP is absent")
    index = stops[occurrence - 1]
    trigger = ordered[index]["t_ns"]
    start = trigger - seconds * 1_000_000_000
    window = [row for row in ordered[:index + 1] if row["t_ns"] >= start]
    return {
        "trigger_ns": trigger,
        "trigger_event": "STOP",
        "stop_occurrence": occurrence,
        "requested_window_ns": seconds * 1_000_000_000,
        "covers_requested_window": ordered[0]["t_ns"] <= start,
        "observed_span_ns": trigger - window[0]["t_ns"],
        "events": window,
        "recent": window[-50:],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("motor_csv", type=Path)
    parser.add_argument("--environment", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stop", type=int, default=1)
    parser.add_argument("--window-s", type=int, default=10)
    args = parser.parse_args()
    raw = args.motor_csv.read_bytes()
    environment = json.loads(args.environment.read_text())
    if environment.get("limits_sha256") != LIMITS_SHA256:
        raise ValueError("Run fingerprint does not match the frozen limits")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8")))
    if reader.fieldnames != ["t_ns", "event", "a", "b"]:
        raise ValueError("Unexpected native motor CSV header")
    rows = []
    for order, row in enumerate(reader):
        if None in row or not all(value is not None for value in row.values()) or not row["event"]:
            raise ValueError(f"Malformed motor row {reader.line_num}")
        rows.append({**row, "t_ns": int(row["t_ns"]), "a": int(row["a"]),
                     "b": int(row["b"]), "csv_row": order})
    if any(row["t_ns"] < 0 for row in rows):
        raise ValueError("Negative guest timestamp")
    result = capture(rows, args.stop, args.window_s)
    all_events = result.pop("events")
    recent = result.pop("recent")
    header = {
        **result, "schema_version": 1, "clock": "guest CLOCK_MONOTONIC",
        "limits_sha256": LIMITS_SHA256, "source_csv_sha256": hashlib.sha256(raw).hexdigest(),
        "environment": environment, "scope": "offline export from existing native CSV",
        "sequence_integrity": "CSV row ordinals only; native recorder loss is not measured",
    }
    args.out.mkdir(exist_ok=False)
    for name, events in (("trigger_window.json", all_events), ("trace_dump.json", recent)):
        (args.out / name).write_text(json.dumps({"header": header, "events": events}, indent=2) + "\n")


if __name__ == "__main__":
    main()
