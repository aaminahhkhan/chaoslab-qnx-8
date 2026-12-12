"""Validate complete QNX armed-lease ledgers and reject unrecognized records."""
import argparse
import json
from pathlib import Path
import re

from limits import LIMITS_SHA256, R1_MS

MODES = ("kill", "disconnect", "expire")
SCHEMA = (
    {"unarmed_baseline"},
    {"lease_fault", "fault_before_ns", "fault_after_ns", "observed_ns", "cause",
     "owner", "disconnected_live", "fault_cycles"},
    {"cleanup_and_untrusted_reset"},
    {"explicit_reset_accepted"},
    {"reset", "baseline_after_resume_ns", "unarmed_after_reset"},
    {"fixture_exit"},
)
SCHEDULING = {
    "lease-observer scheduling: FIFO priority=55",
    "safety_supervisor scheduling: FIFO priority=60",
    "robot_sim scheduling: FIFO priority=30",
}


def parse(text):
    fields = {}
    ready = {}
    scheduling = set()
    index = 0
    for line in text.splitlines():
        if line in SCHEDULING:
            if line in scheduling:
                raise ValueError("Repeated scheduling record")
            scheduling.add(line)
            continue
        process = re.fullmatch(r"(SUPERVISOR_READY|ROBOT_READY) pid=([1-9][0-9]*) chid=([0-9]+)", line)
        if process:
            if process[1] in ready:
                raise ValueError("Repeated ready record")
            ready[process[1]] = int(process[2])
            continue
        record = {}
        for word in line.split():
            token = re.fullmatch(r"([a-z_]+)=([a-zA-Z0-9_]+)", word)
            if not token or token[1] in record:
                raise ValueError("Invalid field or duplicate key")
            record[token[1]] = token[2]
        if index >= len(SCHEMA) or record.keys() != SCHEMA[index]:
            raise ValueError("Unexpected or incomplete record")
        fields.update(record)
        index += 1
    if index != len(SCHEMA) or "SUPERVISOR_READY" not in ready:
        raise ValueError("Incomplete ledger")
    return fields, ready["SUPERVISOR_READY"]


def verify(logs):
    results = []
    for mode in MODES:
        row = dict(mode=mode, verdict="INCONCLUSIVE", limits_sha256=LIMITS_SHA256)
        results.append(row)
        try:
            f, supervisor = parse(logs.get(mode, ""))
            expected = dict(lease_fault=mode, unarmed_baseline="PASS", cause="4",
                            disconnected_live="1", cleanup_and_untrusted_reset="PASS",
                            explicit_reset_accepted="YES", reset="PASS",
                            unarmed_after_reset="PASS", fixture_exit="0")
            if any(f[k] != v for k, v in expected.items()):
                continue
            numeric = [f[k] for k in ("fault_before_ns", "fault_after_ns", "observed_ns",
                                      "owner", "fault_cycles", "baseline_after_resume_ns")]
            if any(not re.fullmatch(r"[0-9]+", value) for value in numeric):
                continue
            before, after, observed, owner, cycles, baseline = map(int, numeric)
        except ValueError:
            continue
        if not (0 < before <= after <= observed and owner == supervisor and cycles > 0):
            continue
        row["upper_ns"] = observed - before
        limit = round(R1_MS * 1e6)
        if observed - after > limit or baseline < 2_000_000_000:
            row["verdict"] = "FAIL"
        elif row["upper_ns"] <= limit:
            row["verdict"] = "PASS"
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    logs = {}
    for mode in MODES:
        path = args.directory / f"{mode}.log"
        if path.is_file():
            logs[mode] = path.read_text()
    rows = verify(logs)
    for row in rows:
        print(json.dumps(row))
    statuses = {row["verdict"] for row in rows}
    return 1 if "FAIL" in statuses else 2 if "INCONCLUSIVE" in statuses else 0


if __name__ == "__main__":
    raise SystemExit(main())
