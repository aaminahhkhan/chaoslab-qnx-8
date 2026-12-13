"""Claims check for prose documents (README, docs/). Overclaiming words are refused unless the same line negates them
("not certified", "never guaranteed"); WCET is refused unless negated. Fenced code blocks are skipped. Exit 1 on any problem."""
import re
import sys
from pathlib import Path

_BANNED = re.compile(r"\b(proven|guaranteed?|guarantees|always|certified|certification|certifies)\b", re.I)
_WCET = re.compile(r"\bWCET\b")
_NEGATED = re.compile(r"\b(not|no|never|nor|without|neither|cannot|isn't|doesn't|don't|makes no|gives no)\b", re.I)


def check_text(text):
    problems, fenced = [], False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if (_BANNED.search(line) or _WCET.search(line)) and not _NEGATED.search(line):
            problems.append((number, line.strip()))
    return problems


def targets(root):
    root = Path(root)
    files = [root / "README.md"] + sorted((root / "docs").glob("*.md"))
    return [f for f in files if f.is_file() and f.name != "contest-rules.txt"]


def main(argv):
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    bad = 0
    files = targets(root)
    if not files:
        print("no documents found to check")
        return 2
    for f in files:
        for number, line in check_text(f.read_text()):
            print(f"{f.relative_to(root)}:{number}: overclaim: {line[:120]}")
            bad += 1
    print(f"checked {len(files)} documents, {bad} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
