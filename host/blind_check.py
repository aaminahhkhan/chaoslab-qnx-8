"""Blind-target checks (plan R5), host only. The sealed description (bug.md) and the answer key are never read by this module
except in `compare`, which refuses to run unless the verdict was recorded BEFORE the sealed file was opened, as shown by
two timestamped record files. Nothing here produces a verdict; it only compares a recorded verdict with the key."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_PREFIXES = ("targets/blind/", "evidence/blind/")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def seal_matches(seal_file, bug_file):
    """True only if the sealed file's hash equals the committed one. Hashes the bytes; the text is not interpreted."""
    recorded = Path(seal_file).read_text().split()[0]
    return recorded == sha256(bug_file)


def allowlist_violations(name_status_lines):
    return [l.split("\t")[-1] for l in name_status_lines if l.strip() and not all(p.startswith(ALLOWED_PREFIXES) for p in l.split("\t")[1:])]


def git_allowlist(base, head="HEAD", root=ROOT):
    out = subprocess.run(["git", "diff", "--name-status", "-M", base, head], cwd=root, capture_output=True, text=True, check=True).stdout
    return allowlist_violations(out.splitlines())


def outcome(verdicts, defective):
    """verdicts: {build: 'PASS'|'FAIL'|'INCONCLUSIVE'}; defective: the build named by the key. Returns the plan's words."""
    if defective not in verdicts or len(verdicts) != 2:
        raise ValueError("need exactly two builds including the defective one")
    other = next(b for b in verdicts if b != defective)
    miss = verdicts[defective] != "FAIL"
    false_alarm = verdicts[other] == "FAIL"
    if miss and false_alarm:
        return "miss and false alarm"
    return "miss" if miss else "false alarm" if false_alarm else "hit"


def compare(evidence_dir, key_text):
    """evidence_dir holds rules.sha256, verdict.json, verdict_recorded.txt (ISO time) and opened_at.txt (ISO time)."""
    d = Path(evidence_dir)
    try:
        recorded = (d / "verdict_recorded.txt").read_text().strip()
        opened = (d / "opened_at.txt").read_text().strip()
    except OSError as error:
        raise ValueError(f"order records missing, comparison refused: {error}") from error
    if not recorded < opened:      # ISO 8601 UTC strings of equal form compare in time order
        raise ValueError("the sealed file was opened before the verdict was recorded; comparison refused")
    verdict = json.loads((d / "verdict.json").read_text())["verdicts"]
    match = re.fullmatch(r"\s*defective\s*=\s*(\S+)\s*", key_text)
    if not match:
        raise ValueError("key must be a single line 'defective=<build>'")
    return outcome(verdict, match.group(1))


if __name__ == "__main__":
    print("use the functions from a script; see evidence/blind/")
    sys.exit(2)
