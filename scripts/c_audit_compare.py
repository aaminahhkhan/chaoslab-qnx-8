#!/usr/bin/env python3
"""Compare analyser findings with evidence/c_audit/baseline.txt.
Baseline rows: `path | check | accepted-or-open | reason`. Exit 0: no finding beyond accepted baseline rows.
Exit 1: a new finding, or a baseline row that matches nothing. Exit 3: only baselined findings remain but some are still open."""
import argparse
from dataclasses import dataclass, field
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
MIN_REASON = 20
TIDY_LINE = re.compile(r"^(?P<path>/[^:\s]+):\d+:\d+: (?:error|warning): .*\[(?P<checks>[^\]]+)\]$")
CPP_LINE = re.compile(r"^(?P<path>[^:\s]+):\d+:\d+: (?:error|warning|style|performance|portability): .*\[(?P<check>[A-Za-z0-9_.\-]+)\]$")


def _repo_path(path):
    marker = "/chaoslab-qnx/"
    return path.split(marker, 1)[1] if marker in path else None


def parse_tidy(text):
    found = set()
    for line in text.splitlines():
        m = TIDY_LINE.match(line)
        if not m:
            continue
        rel = _repo_path(m["path"])
        checks = ",".join(c for c in m["checks"].split(",") if c != "-warnings-as-errors")
        if rel and checks:
            found.add((rel, checks))
    return found


def parse_cppcheck(text):
    return {(m["path"], m["check"]) for m in map(CPP_LINE.match, text.splitlines()) if m}


def load_baseline(text):
    rows = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 4 or not all(parts[:3]):
            raise ValueError(f"baseline line {number}: need `path | check | status | reason`")
        path, check, status, reason = parts
        if status not in ("accepted", "open"):
            raise ValueError(f"baseline line {number}: status must be accepted or open, not {status!r}")
        if len(reason) < MIN_REASON:
            raise ValueError(f"baseline line {number}: the reason is too short to be a justification")
        if (path, check) in rows:
            raise ValueError(f"baseline line {number}: duplicate entry for {path} {check}")
        rows[(path, check)] = (status, reason)
    return rows


@dataclass
class Result:
    new: list = field(default_factory=list)
    stale: list = field(default_factory=list)
    open: list = field(default_factory=list)

    @property
    def exit_code(self):
        return 1 if self.new or self.stale else 3 if self.open else 0


def compare(findings, baseline):
    result = Result()
    result.new = sorted(f for f in findings if f not in baseline)
    result.stale = sorted(k for k in baseline if k not in findings)
    result.open = sorted(k for k, (status, _) in baseline.items() if status == "open" and k in findings)
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline", type=Path, default=ROOT / "evidence/c_audit/baseline.txt")
    p.add_argument("--tidy", type=Path)
    p.add_argument("--cppcheck", type=Path)
    args = p.parse_args(argv)
    findings = set()
    try:
        if args.tidy:
            findings |= parse_tidy(args.tidy.read_text())
        if args.cppcheck:
            findings |= parse_cppcheck(args.cppcheck.read_text())
        baseline = load_baseline(args.baseline.read_text())
    except (OSError, ValueError) as error:
        print("INFRASTRUCTURE ERROR:", error)
        return 1
    result = compare(findings, baseline)
    for kind, items in (("NEW", result.new), ("STALE baseline entry", result.stale), ("OPEN", result.open)):
        for path, check in items:
            print(f"{kind}: {path} {check}")
    print(f"findings={len(findings)} baselined={len(findings) - len(result.new)} new={len(result.new)} "
          f"stale={len(result.stale)} open={len(result.open)}")
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
