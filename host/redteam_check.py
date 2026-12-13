"""Structure check for evidence/redteam_review.md (plan R4): at least ten entries; each has a claim heading, an Objection, an Evidence line whose
backticked paths all exist, and an Open item or fix line; the text passes the claims check."""
import re
import sys
from pathlib import Path

import docs_claims

MIN_ENTRIES = 10


def check(text, root):
    problems = []
    parts = re.split(r"(?m)^### (\d+)\. ", text)
    entries = [(parts[i], parts[i + 1]) for i in range(1, len(parts) - 1, 2)]
    if len(entries) < MIN_ENTRIES:
        problems.append(f"{len(entries)} entries, need at least {MIN_ENTRIES}")
    for number, body in entries:
        for label in ("Objection:", "Evidence:", "Open item or fix:"):
            if not re.search(r"(?m)^" + re.escape(label), body):
                problems.append(f"entry {number}: missing '{label}'")
        evidence = re.findall(r"(?m)^Evidence:(.*)$", body)
        paths = re.findall(r"`([^`]+)`", evidence[0]) if evidence else []
        if not paths:
            problems.append(f"entry {number}: Evidence names no file")
        for p in paths:
            if not (Path(root) / p).exists():
                problems.append(f"entry {number}: {p} does not exist")
    for lineno, line in docs_claims.check_text(text):
        problems.append(f"claims check: line {lineno}: {line[:80]}")
    return problems


def main(argv):
    root = Path(__file__).resolve().parents[1]
    problems = check((root / "evidence" / "redteam_review.md").read_text(), root)
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
