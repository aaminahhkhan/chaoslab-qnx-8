#!/usr/bin/env python3
"""C mutation check on the real QNX guest. Each mutant is applied to a fresh copy of target/, built with -Werror, and run
against the C tests on the guest. KILLED: a test failed. SURVIVED: every test passed (a gap in the tests). INVALID: the mutant
did not build, so it proves nothing. INFRASTRUCTURE: the guest run itself failed. EQUIVALENT: survived and carries a written reason.
Exit 0 only if every mutant is KILLED or EQUIVALENT; 1 if any SURVIVED; 3 if the baseline fails or a run was INVALID/INFRASTRUCTURE."""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Mutant:
    id: str
    file: str
    old: str
    new: str
    runner: str                    # "unit" (C unit tests), "rmfuzz" (resource-manager fuzz client) or "supervisor" (phase B independent services)
    equivalent_reason: str = None  # set only after a survivor was shown not to change behaviour


@dataclass(frozen=True)
class Outcome:
    kind: str                      # built | build_failed | infrastructure
    tests_passed: bool = None


MUTANTS = [
    Mutant("C01", "target/chaoslab_cmd.h", "if (*p < '1' || *p > '9')", "if (*p < '0' || *p > '9')", "unit"),
    Mutant("C02", "target/chaoslab_cmd.h", " || memchr(text, '\\0', length))", ")", "unit",
           equivalent_reason="The NUL check is redundant: the printable-character loop that follows rejects every byte below 0x20, "
                             "NUL included, over exactly the bytes copied, so the parser's answer cannot change."),
    Mutant("C03", "target/chaoslab_cmd.h", "if (++digits > 3)", "if (++digits > 4)", "unit",
           equivalent_reason="A fourth digit makes the value at least 1000, and the range checks (priority 49, count 4) reject it "
                             "anyway; four digits cannot overflow an int, so no input changes the result."),
    Mutant("C05", "target/chaoslab_cmd.h", "if (++digits > 3)", "if (++digits > 10)", "unit"),
    Mutant("C04", "target/chaoslab_cmd.h", "priority > CPU_SPIKE_MAX_PRIO ||", "priority > CPU_SPIKE_MAX_PRIO + 1 ||", "unit"),
    Mutant("F01", "target/flight_recorder.h", "atomic_store_explicit(&slot->gen, 2 * seq - 1, memory_order_relaxed);",
           "atomic_store_explicit(&slot->gen, 2 * seq, memory_order_relaxed);", "unit"),
    Mutant("F02", "target/flight_recorder.h", "if (atomic_load_explicit(&ring->frozen, memory_order_acquire)) {", "if (0) {", "unit"),
    Mutant("F03", "target/flight_recorder.h", "atomic_fetch_add_explicit(&ring->lost_after_freeze, 1,",
           "atomic_fetch_add_explicit(&ring->lost_after_freeze, 0,", "unit"),
    Mutant("F04", "target/flight_recorder.h", "slot->cycles = cycles;", "slot->cycles = cycles + 1;", "unit"),
    Mutant("T01", "target/trial_deadline.h", "if (deadline > UINT64_MAX - COMMAND_IPC_BUDGET_NS)", "if (0)", "unit"),
    Mutant("T02", "target/trial_deadline.h", "deadline > UINT64_MAX - offset_ns)", "deadline > UINT64_MAX)", "unit"),
    Mutant("T03", "target/trial_deadline.h", "return wait_until_trial_time(deadline + offset_ns);", "return wait_until_trial_time(deadline);", "unit"),
    Mutant("T04", "target/trial_deadline.h", "if (*value < '0' || *value > '9' || *end || errno ||", "if (*end || errno ||", "unit"),
    Mutant("R01", "target/chaoslab_rm.c", "    if (kind == FILE_CONTROL)\n        return EBADF;\n", "", "rmfuzz"),
    Mutant("R02", "target/chaoslab_rm.c", "    if (((chaos_attr_t *)ocb->attr)->kind != FILE_CONTROL)\n        return EBADF;\n", "", "rmfuzz"),
    Mutant("R03", "target/chaoslab_rm.c", "} else if (bytes == 0 || bytes > CMD_MAX_BYTES) {", "} else if (bytes == 0) {", "rmfuzz"),
    # Supervisor and its freshness helper, judged by scripts/test_phase_b_independent.sh (freeze, kill, starve and command faults).
    Mutant("S01", "target/supervision.h", "return stamp && stamp <= now && now - stamp < budget;", "return stamp && stamp <= now && now - stamp < budget * 1000;", "supervisor"),
    Mutant("S02", "target/safety_supervisor.c", "        else if (!heartbeat || !command)\n            latch(", "        else if (!heartbeat && !command)\n            latch(", "supervisor"),
    Mutant("S03", "target/safety_supervisor.c", "!heartbeat ? CAUSE_HEARTBEAT : CAUSE_COMMAND);", "!heartbeat ? CAUSE_COMMAND : CAUSE_HEARTBEAT);", "supervisor"),
    Mutant("S04", "target/safety_supervisor.c", "    atomic_store_explicit(&state->actuator->mode, SAFE_ESTOP, memory_order_release);\n}", "}", "supervisor"),
    Mutant("S05", "target/safety_supervisor.c", "    if (count < ACTUATOR_MAX_STOPS) {", "    if (0) {", "supervisor"),
]


def apply(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"pattern occurs {text.count(old)} times, need exactly 1")
    return text.replace(old, new)


def prepare_tree(work):
    shutil.copytree(ROOT / "target", Path(work) / "target", dirs_exist_ok=True)


def apply_to_tree(mutant, work):
    path = Path(work) / mutant.file
    path.write_text(apply(path.read_text(), mutant.old, mutant.new))


def classify(outcome):
    if outcome.kind == "build_failed":
        return "INVALID"
    if outcome.kind != "built":
        return "INFRASTRUCTURE"
    return "SURVIVED" if outcome.tests_passed else "KILLED"


def run(mutants, runner, apply_patch=apply_to_tree):
    kinds = sorted({m.runner for m in mutants})
    for kind in kinds:
        base_id = "baseline" if len(kinds) == 1 else f"baseline:{kind}"
        work = tempfile.mkdtemp(prefix="c_mut_base_")
        prepare_tree(work)
        outcome = runner(Mutant(base_id, "", "", "", kind), work)
        shutil.rmtree(work, ignore_errors=True)
        if not (outcome.kind == "built" and outcome.tests_passed):
            return {"results": [], "killed": 0, "total": len(mutants), "exit_code": 3, "note": f"unmutated baseline failed for {kind}"}
    results = []
    for m in mutants:
        work = tempfile.mkdtemp(prefix=f"c_mut_{m.id}_")
        try:
            prepare_tree(work)
            apply_patch(m, work)
            verdict = classify(runner(m, work))
            if verdict == "SURVIVED" and m.equivalent_reason:
                verdict = "EQUIVALENT"
        finally:
            shutil.rmtree(work, ignore_errors=True)
        results.append({"id": m.id, "file": m.file, "verdict": verdict, "equivalent_reason": m.equivalent_reason})
        print(f"{m.id} {m.file}: {verdict}", flush=True)
    verdicts = [r["verdict"] for r in results]
    code = 3 if any(v in ("INVALID", "INFRASTRUCTURE") for v in verdicts) else 1 if "SURVIVED" in verdicts else 0
    return {"results": results, "killed": verdicts.count("KILLED"), "total": len(mutants), "exit_code": code}


def guest_runner(mutant, work):
    out = Path(work) / "out"
    env = dict(os.environ)
    if mutant.runner == "unit":
        proc = subprocess.run(["bash", str(ROOT / "scripts/run_c_unit_tests.sh"), str(Path(work) / "target"), str(out)],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
        if proc.returncode == 0:
            return Outcome("built", tests_passed=True)
        if proc.returncode == 1 and "UNIT " in proc.stdout:
            return Outcome("built", tests_passed=False)
        return Outcome("build_failed" if proc.returncode == 3 and "BUILD_FAILED" in proc.stdout else "infrastructure")
    env["CHAOSLAB_TARGET_DIR"] = str(Path(work) / "target")
    if mutant.runner == "supervisor":
        proc = subprocess.run(["bash", str(ROOT / "scripts/test_phase_b_independent.sh")], cwd=ROOT, env=env, capture_output=True,
                              text=True, timeout=900)
        verdict_lines = [l for l in proc.stdout.splitlines() if l.startswith("INDEPENDENT_VERDICT ")]
        if proc.returncode == 3 and "BUILD_FAILED" in proc.stdout:
            return Outcome("build_failed")
        if len(verdict_lines) == 1 and verdict_lines[0] == "INDEPENDENT_VERDICT PASS" and proc.returncode == 0:
            return Outcome("built", tests_passed=True)
        if len(verdict_lines) == 1 and verdict_lines[0] == "INDEPENDENT_VERDICT FAIL" and proc.returncode not in (0, 3, 4):
            return Outcome("built", tests_passed=False)
        return Outcome("infrastructure")
    proc = subprocess.run(["bash", str(ROOT / "scripts/test_q2_resmgr_fuzz.sh")], cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
    if proc.returncode == 0 and "PASS" in proc.stdout:
        return Outcome("built", tests_passed=True)
    if proc.returncode == 1 and "FAIL" in proc.stdout:
        return Outcome("built", tests_passed=False)
    return Outcome("infrastructure")


def table(report):
    lines = ["| id | file | verdict |", "| --- | --- | --- |"]
    lines += [f"| {r['id']} | `{r['file']}` | {r['verdict']} |" for r in report["results"]]
    lines.append(f"\nkilled {report['killed']} of {report['total']}; exit code {report['exit_code']}")
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="JSON report path")
    p.add_argument("--only", help="comma-separated mutant ids")
    args = p.parse_args(argv)
    chosen = [m for m in MUTANTS if not args.only or m.id in args.only.split(",")]
    report = run(chosen, guest_runner)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(table(report))
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
