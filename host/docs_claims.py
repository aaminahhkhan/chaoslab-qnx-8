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


# Work that the repository can show evidence for. A sentence that says the work is not done, recorded or run yet, or lists it as
# still to come, is stale once the evidence file exists (a reviewer found three documents still saying real-hardware work was not done).
_TOPICS = {
    "hardware": (r"real[- ]hardware|hardware campaigns?|\breal PC\b|\bHP (desktop|PC)\b", "evidence/hardware/HP_REAL_HARDWARE.md"),
    "soak": (r"\bsoak\b", "evidence/soak/summary.txt"),
    "blind": (r"\bthe (first )?blind target\b", "evidence/blind/comparison.md"),
}
_NOT_DONE = re.compile(r"(not (been )?(done|recorded|run|made|available|started)( yet)?|not yet|no [\w -]{0,30}yet|still to (do|come)|^\s*(next|what is next)\b|\bis next\b|are next\b|\bnext:)", re.I)


def done_topics(root):
    return {name for name, (_, path) in _TOPICS.items() if (Path(root) / path).is_file()}


def check_stale(text, topics):
    problems, fenced, upcoming = [], False, False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if line.startswith("#"):
            upcoming = bool(re.search(r"\bnext\b|still to do|future work|planned", line, re.I))   # a section that lists work still to come
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):      # one sentence at a time, so an unrelated "not yet" nearby is not blamed
            if any(re.search(_TOPICS[t][0], sentence, re.I) for t in topics) and (upcoming or _NOT_DONE.search(sentence)):
                problems.append((number, sentence.strip()))
                break
    return problems


def targets(root):
    root = Path(root)
    files = [root / "README.md"] + sorted((root / "docs").glob("*.md"))
    return [f for f in files if f.is_file()]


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
        for number, line in check_stale(f.read_text(), done_topics(root)):
            print(f"{f.relative_to(root)}:{number}: stale (the evidence exists): {line[:120]}")
            bad += 1
    print(f"checked {len(files)} documents, {bad} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
