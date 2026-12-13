"""Ledger writing and resuming. The ledger (results.jsonl) is append-only: every row is written whole, flushed and synced
before the next trial starts, a failed write leaves the earlier rows intact, and a half-written last line is moved aside
(never deleted) before a run is resumed. A resumed run must match its recorded plan exactly or it is refused."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path


class LedgerWriteError(OSError):
    """The ledger could not be written; the earlier rows are intact."""


class LedgerCorrupt(ValueError):
    """A complete ledger line is not valid JSON; nothing was changed."""


class ResumeRefused(ValueError):
    """The run cannot be resumed; the reason is the message."""


class LedgerWriter:
    def __init__(self, path, append=False):
        flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if append else os.O_EXCL)
        self._fd = os.open(path, flags, 0o644)
        self._offset = os.fstat(self._fd).st_size

    def append(self, row):
        data = (json.dumps(row) + "\n").encode()
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(self._fd, view):]
            os.fsync(self._fd)
        except OSError as error:
            try:
                os.ftruncate(self._fd, self._offset)   # drop any half-written row; the earlier rows stay
            except OSError:
                pass
            raise LedgerWriteError(f"cannot write the ledger row: {error}") from error
        self._offset += len(data)

    def close(self):
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _check_lines(data):
    for number, line in enumerate(data.split(b"\n")[:-1], 1):
        try:
            json.loads(line)
        except ValueError:
            raise LedgerCorrupt(f"ledger line {number} is not valid JSON; nothing was changed") from None


def quarantine_tail(path):
    """Move an unterminated last line to results.partial (appended, never overwritten). Returns the bytes moved."""
    path = Path(path)
    data = path.read_bytes()
    if not data or data.endswith(b"\n"):
        _check_lines(data)
        return 0
    complete, _, tail = data.rpartition(b"\n")
    keep = complete + b"\n" if complete else b""
    _check_lines(keep)
    partial = path.with_name("results.partial")
    with partial.open("ab") as f:
        f.write(tail + b"\n")
        f.flush()
        os.fsync(f.fileno())
    with path.open("r+b") as f:
        f.truncate(len(keep))
        f.flush()
        os.fsync(f.fileno())
    return len(tail)


@dataclass
class ResumePlan:
    run_dir: Path
    done: int
    todo: list
    tail_bytes: int = 0
    rows: list = field(default_factory=list)


def resume_plan(run_dir, rules_sha256, seed, cases, builds, limits_sha256, guest_config):
    run_dir = Path(run_dir)
    try:
        plan = json.loads((run_dir / "predeclared.json").read_text())
    except (OSError, ValueError) as error:
        raise ResumeRefused(f"no readable plan in {run_dir}: {error}") from None
    if (run_dir / "completion.json").exists():
        raise ResumeRefused("the run is already finished (it has a completion record)")
    if "guest_config" not in plan:
        raise ResumeRefused("this run did not record its guest config, so it cannot be checked against the guest (it predates resume support)")
    checks = (("rules file", plan.get("rules_sha256"), rules_sha256), ("seed", plan.get("seed"), seed),
              ("scenarios", [list(c) for c in plan.get("cases", [])], [list(c) for c in cases]),
              ("builds", plan.get("builds"), list(builds)), ("limits hash", plan.get("limits_sha256"), limits_sha256),
              ("guest config", plan.get("guest_config"), guest_config))
    for name, recorded, now in checks:
        if recorded != now:
            raise ResumeRefused(f"the {name} differs from the recorded run (recorded {recorded!r}, now {now!r}); a changed run is not resumed")
    # Planning only reads: nothing on disk changes until apply_resume, so a refusal leaves the run exactly as it was.
    path = run_dir / "results.jsonl"
    data = path.read_bytes() if path.exists() else b""
    whole, _, tail = data.rpartition(b"\n")
    complete = whole + b"\n" if whole else b""
    try:
        _check_lines(complete)
    except LedgerCorrupt as error:
        raise ResumeRefused(str(error)) from None
    rows = [json.loads(l) for l in complete.splitlines()]
    order = [(b, i) for b in plan["builds"] for i in range(len(plan["cases"]))]
    if len(rows) > len(order):
        raise ResumeRefused(f"the ledger has {len(rows)} rows but the plan has only {len(order)} trials")
    if [(r.get("build"), r.get("scenario_id")) for r in rows] != order[:len(rows)]:
        raise ResumeRefused("the ledger rows are not the planned order, so the run is not resumed")
    return ResumePlan(run_dir, len(rows), order[len(rows):], len(tail), rows)


def set_aside_interrupted(run_dir, plan):
    """Keep the folder of a trial that was running when the run stopped under a new name; it is never deleted or reused."""
    kept = []
    if not plan.todo:
        return kept
    build, index = plan.todo[0]
    folder = Path(run_dir) / "trials" / build / f"{index:03d}"
    if folder.exists():
        number = 1
        while folder.with_name(f"{folder.name}.interrupted-{number}").exists():
            number += 1
        target = folder.with_name(f"{folder.name}.interrupted-{number}")
        folder.rename(target)
        kept.append(target)
    return kept


def apply_resume(run_dir, plan):
    """The changes a resume makes, after every check has passed: the torn tail goes to results.partial and the trial that was
    running is set aside. Returns the folders set aside."""
    if (Path(run_dir) / "results.jsonl").exists():
        quarantine_tail(Path(run_dir) / "results.jsonl")
    return set_aside_interrupted(run_dir, plan)


def disk_counts(run_dir):
    """What the completion record states about interruptions, read from disk so a refused attempt cannot hide any."""
    run_dir = Path(run_dir)
    partial = run_dir / "results.partial"
    return dict(quarantined_bytes=partial.stat().st_size if partial.exists() else 0,
                interrupted_attempts=len(list((run_dir / "trials").glob("*/*.interrupted-*"))) if (run_dir / "trials").exists() else 0)
