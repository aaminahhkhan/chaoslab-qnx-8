"""Strictly validate the complete armed-lease KVM evidence ledger."""
import argparse
import json
from pathlib import Path
import re

from limits import LIMITS_SHA256, R1_MS

MODES = ("kill", "disconnect", "expire")
FAULT = (r"lease_fault=(kill|disconnect|expire) fault_before_ns=(\d+) fault_after_ns=(\d+) "
         r"observed_ns=(\d+) cause=(\d+) owner=(\d+) disconnected_live=([01]) fault_cycles=(\d+)")


def verify(logs):
    results = []
    for mode in MODES:
        text = logs.get(mode, "")
        row = dict(mode=mode, verdict="INCONCLUSIVE", limits_sha256=LIMITS_SHA256)
        faults = re.findall(rf"^{FAULT}$", text, re.M)
        owners = re.findall(r"^SUPERVISOR_READY pid=(\d+) chid=\d+$", text, re.M)
        resets = re.findall(r"^reset=PASS baseline_after_resume_ns=(\d+) unarmed_after_reset=PASS$", text, re.M)
        statuses = re.findall(r"^fixture_exit=(\d+)$", text, re.M)
        if len(faults) == len(owners) == len(statuses) == 1 and faults[0][0] == mode:
            before, after, observed, cause, owner, alive, cycles = map(int, faults[0][1:])
            if (0 < before <= after <= observed and owner == int(owners[0]) and cause == 4
                    and cycles and alive == 1):
                row["upper_ns"] = observed - before
                if observed - after > round(R1_MS * 1e6):
                    row["verdict"] = "FAIL"
                else:
                    milestones = ("unarmed_baseline=PASS", f"lease_fault={mode} ",
                                  "cleanup_and_untrusted_reset=PASS", "explicit_reset_accepted=YES",
                                  "reset=PASS ")
                    positions = [text.find(line) for line in milestones]
                    if (len(resets) == 1 and statuses == ["0"] and positions[0] >= 0
                            and positions == sorted(set(positions))
                            and all(text.count(line) == 1 for line in milestones)):
                        if int(resets[0]) < 2_000_000_000:
                            row["verdict"] = "FAIL"
                        elif row["upper_ns"] <= round(R1_MS * 1e6):
                            row["verdict"] = "PASS"
        results.append(row)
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
