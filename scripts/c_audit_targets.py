#!/usr/bin/env python3
"""Compile every program the rules files under targets/ declare, with its own flags, for every architecture.

The rules files are found by content (a top-level [[artifact]] table), not by name, and each is read through the strict
loader. Each declared artifact and build is compiled the way a campaign builds it (host/supervised_campaign.py: qcc,
-Wall -Wextra -Werror -O2, -I target, -I the source folder, the declared flags) and linked, once per variant in
host/guest_config.py. Called by scripts/c_audit.sh after the QNX SDK environment is loaded.

Exit 0: every pair compiled. Exit 1: at least one compile failure (each is printed). Exit 3: a rules file did not load.
"""
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import guest_config  # noqa: E402
import rules  # noqa: E402


def rules_files(root):
    found = []
    for path in sorted((Path(root) / "targets").rglob("*.toml")):
        with path.open("rb") as f:
            if "artifact" in tomllib.load(f):
                found.append(path)
    return found


def jobs(root):
    """Unique (source relative to root, flags) pairs over every rules file, in a stable order."""
    seen = []
    for path in rules_files(root):
        target = rules.load(path)
        for item in target.artifacts + target.builds:
            job = (str(Path(item["source"]).resolve().relative_to(Path(root).resolve())), tuple(item["flags"]))
            if job not in seen:
                seen.append(job)
    return seen


def command(variant, source, flags, output):
    source = Path(source)
    return ["qcc", variant, "-Wall", "-Wextra", "-Werror", "-O2", "-I" + str(ROOT / "target"),
            "-I" + str(source.parent), *flags, "-o", str(output), str(source)]


def main():
    try:
        work = jobs(ROOT)
    except (rules.RulesError, OSError, tomllib.TOMLDecodeError) as error:
        print(f"rules files: could not load: {error}")
        return 3
    failed = 0
    count = 0
    with tempfile.TemporaryDirectory() as tmp:
        for variant in guest_config.QCC_VARIANTS.values():
            for source, flags in work:
                count += 1
                r = subprocess.run(command(variant, ROOT / source, list(flags), Path(tmp) / "x"),
                                   capture_output=True, text=True)
                if r.returncode != 0:
                    failed = 1
                    print(f"COMPILE FAIL {variant} {source} {' '.join(flags)}")
                    print(r.stdout + r.stderr, file=sys.stderr)
    print(f"compiled {count} rules-file program/architecture pairs with -Wall -Wextra -Werror "
          f"({len(work)} programs from {len(rules_files(ROOT))} rules files)")
    return failed


if __name__ == "__main__":
    sys.exit(main())
