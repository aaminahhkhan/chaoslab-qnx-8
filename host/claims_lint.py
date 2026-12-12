"""Claims check: reject overclaiming words and unqualified numbers in generated report text."""
import re

_BANNED = re.compile(r"\b(proven|guaranteed?|guarantees|always|certified)\b", re.I)
_WCET = re.compile(r"\bWCET\b")
_NOT = re.compile(r"\bnot\b|\bno\b", re.I)
_RATE = re.compile(r"\b\d+/\d+\b|\b\d+(?:\.\d+)?%")
_OUTCOME = re.compile(r"fail|pass|detect", re.I)
_BOUND = re.compile(r"upper bound|lower bound|interval", re.I)
_MS = re.compile(r"\b\d+(?:\.\d+)?\s*ms\b")
_LABEL = re.compile(r"observed|limit|bound|interval", re.I)


def lint(text):
    problems = []
    for number, line in enumerate(text.splitlines(), 1):
        def add(rule):
            problems.append({"line": number, "rule": rule, "text": line.strip()})
        if _BANNED.search(line):
            add("overclaiming word")
        if _WCET.search(line) and not _NOT.search(line):
            add("WCET is never claimed from a measured maximum")
        if _RATE.search(line.replace("95%", "")) and _OUTCOME.search(line) and not _BOUND.search(line):
            add("rate without an interval or bound")
        if _MS.search(line) and not _LABEL.search(line):
            add("millisecond value without an observed, limit or bound label")
    return problems
