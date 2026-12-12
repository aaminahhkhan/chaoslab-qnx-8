"""Find reports that show a build PASS on fewer trials than the minimum-trials gate, and mark them superseded.

A PASS on fewer than min_trials trials is not a PASS under the current rules (it would now be INCONCLUSIVE), so the
old report must say so and point to the run that replaces it. Usage:
  supersede_check.py ROOT                         list unmarked reports (exit 1 if any)
  supersede_check.py ROOT --mark NEW_RUN          mark every listed report as superseded by NEW_RUN"""
import argparse
import json
import sys
import tomllib
from pathlib import Path

DEFAULT_MIN_TRIALS = 30


def _gate(directory):
    for rules in sorted(directory.rglob("rules.toml")):
        try:
            return tomllib.loads(rules.read_text()).get("campaign", {}).get("min_trials", DEFAULT_MIN_TRIALS)
        except (OSError, ValueError):
            return DEFAULT_MIN_TRIALS
    return DEFAULT_MIN_TRIALS


def unmarked(root):
    found = []
    for verdict_file in sorted(Path(root).rglob("suite-verdict.json")):
        directory = verdict_file.parent
        if (directory / "SUPERSEDED.md").exists():
            continue
        try:
            data = json.loads(verdict_file.read_text())
            passes = [b for b, v in data["verdicts"].items() if v == "PASS"]
            short = data["cases"] < _gate(directory)
        except (OSError, ValueError, KeyError, TypeError):
            found.append(directory)       # cannot be read: reported, never skipped
            continue
        if passes and short:
            found.append(directory)
    return found


def mark(directory, replacement):
    Path(directory, "SUPERSEDED.md").write_text(
        "SUPERSEDED\n\nThis report shows a PASS on fewer trials than the minimum-trials gate now requires "
        "(audit 2, Section 29 of the plan). Under the current rules that build is INCONCLUSIVE here.\n"
        f"Replaced by: {replacement}\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--mark", metavar="NEW_RUN")
    args = parser.parse_args(argv)
    found = unmarked(args.root)
    for directory in found:
        print(directory)
        if args.mark:
            mark(directory, args.mark)
    return 1 if found and not args.mark else 0


if __name__ == "__main__":
    sys.exit(main())
