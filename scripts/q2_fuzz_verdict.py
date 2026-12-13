#!/usr/bin/env python3
"""Verdict of one resource-manager fuzz run folder. Exit 0 PASS, 1 FAIL, 2 INCONCLUSIVE (evidence missing or inconsistent).
A manager that stopped answering during the run is a FAIL: the fuzz client's own record shows it."""
import re
import sys
from pathlib import Path


def kv(path):
    values = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.startswith("run "):
            key, value = line.split("=", 1)
            if key in values:
                raise ValueError(f"duplicate key {key} in {path.name}")
            values[key] = value
    return values


def main(argv):
    out = Path(argv[1])
    try:
        fuzz = (out / "fuzz.txt").read_text()
        nodump = (out / "recorder-nodump.txt").read_text().splitlines()
        before, after, status = kv(out / "metrics-before.txt"), kv(out / "metrics-after.txt"), kv(out / "status-after.txt")
    except (OSError, ValueError) as error:
        print("INCONCLUSIVE:", error)
        return 2
    summary = re.findall(r"^FUZZ_SUMMARY cases=(\d+) failures=(\d+)$", fuzz, re.M)
    exit_line = re.findall(r"^FUZZ_EXIT rc=(\d+)$", fuzz, re.M)
    if len(summary) != 1 or len(exit_line) != 1:
        print("INCONCLUSIVE: the fuzz client did not finish")
        return 2
    cases, failures = map(int, summary[0])
    bad = [line for line in fuzz.splitlines() if line.startswith("FUZZ case=") and line.endswith(" BAD")]
    try:
        rejected = int(after["rejected_malformed"]) - int(before["rejected_malformed"])
        answering = True
    except (KeyError, ValueError):
        rejected, answering = 0, False
    # C-6: a recorder read before any dump exists must fail with ENOENT (errno 2), never read as an empty file.
    expected = "CLIENT_RESULT op=read uid=-1 bytes=0 calls=0 errno=2"
    probe_ok = nodump == [expected]
    print(f"recorder_nodump_probe={'OK' if probe_ok else 'BAD'}")
    print(f"cases={cases} failures={failures} bad_lines={len(bad)} rejected_malformed_delta={rejected} "
          f"manager_answering={answering} state={status.get('state')}")
    if not probe_ok or failures or bad or exit_line[0] != "0" or not answering or status.get("state") != "RUNNING" or rejected < 1:
        print("FAIL")
        return 1
    print("PASS (no violation seen in these cases; not proof)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
