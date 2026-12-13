"""Run a rules-file campaign on the dedicated local KVM guest: build, stage, run every trial once, keep every row."""
import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import tarfile
import tempfile

import adapters
import chaoslab
import dataclasses
import guest_config
import guest_script
import ledger_io
import rules as rules_module
from guest_storage import archive_deployment, archive_trials, check_space, deployment_path, orphan_pids
from limits import LIMITS_SHA256, ROOT
from run_fingerprint import record_environment
from timeline import repeat_cases

DEFAULT_TARGET = ROOT / "targets" / "navmotor.toml"
HELPERS = ("hog_ms", "load_marker", "chaoslab_inject")
SELECTION = {"both": ("planted_bug", "candidate"), "buggy": ("planted_bug",), "fixed": ("candidate",)}


def save(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


def checked(command):
    reply = chaoslab.remote(command, capture=True)
    reply.check_returncode()
    return reply.stdout


def stage(target, output, cleanup):
    guest = deployment_path(output)
    checked("mkdir " + guest)
    cleanup.callback(archive_deployment, output)
    inputs = {a["id"]: (Path(a["source"]), a["flags"]) for a in target.artifacts}
    inputs.update({b["name"]: (Path(b["source"]), b["flags"]) for b in target.builds})
    helpers = HELPERS + (("chaoslab_watch",) if target.adapter["kind"] == "blackbox" else ())
    inputs.update({name: (ROOT / "target" / (name + ".c"), []) for name in helpers})
    manifest = {}
    for name, (source, flags) in inputs.items():
        binary = output / name
        command = ["qcc", chaoslab._GUEST.qcc_variant, "-Wall", "-Wextra", "-Werror", "-O2", "-I" + str(ROOT / "target"),
                   "-I" + str(source.parent), *flags, "-o", str(binary), str(source)]
        subprocess.run(command, check=True, timeout=45)
        data = binary.read_bytes()
        path = guest + "/" + name
        subprocess.run(chaoslab.SSH + [f"cat > {path} && chmod 700 {path}"], input=data, check=True, timeout=15)
        if subprocess.check_output(chaoslab.SSH + ["cat " + path], timeout=15) != data:
            raise ValueError("Deployment byte mismatch: " + name)
        manifest[name] = {"command": command, "sha256": hashlib.sha256(data).hexdigest()}
    save(output / "deployed.json", manifest)
    return guest


def trial(target, output, guest, index, build, spec, script, prefix):
    fault, load, jitter = spec
    load_spec = target.load_spec(load)
    priority, copies = load_spec["priority"], load_spec["copies"]
    work = output / "trials" / build / f"{index:03d}"
    work.mkdir(parents=True)
    remote = f"/tmp/chaoslab-matrix-{prefix}-{index}"
    (work / "guest-trial-dir.txt").write_text(remote + "\n")   # written before the guest is touched, so an interrupted trial can be found
    row = dict(scenario_id=index, build=build, fault=fault, load=load, jitter_us=jitter,
               rules_sha256=target.sha256, adapter_level=target.adapter_level, guest_trial_dir=remote,
               **adapters.initial_verdicts(target, fault, copies))
    if target.frozen_limits:
        row["limits_sha256"] = LIMITS_SHA256
    args = shlex.join([remote, guest, build, fault, str(jitter), str(priority), str(copies),
                       secrets.token_hex(8), target.signal(fault)])
    try:
        check_space(checked("df -k /tmp"))
        reply = chaoslab.remote(f"sh -c {shlex.quote(script)} trial {args}", capture=True,
                                timeout=target.campaign["trial_timeout_s"])
        terminal = reply.stdout + reply.stderr
        (work / "terminal.log").write_text(terminal)
        archive_trials([remote], work / "guest.tar")
        reply.check_returncode()
        name = target.adapter["file"]
        with tarfile.open(work / "guest.tar") as archive:
            raw = archive.extractfile(remote.split("/")[-1] + "/" + name).read().decode("ascii")
        (work / name).write_text(raw)
        fields, verdicts, clocks = adapters.evaluate_trial(target, fault, copies, terminal, raw)
        if clocks is not None:
            save(work / "clocks.json", clocks)
        row.update(fields)
        row.update(verdicts)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, tarfile.TarError) as error:
        row["error"] = str(error)
    return row


def unused_name(folder, stem, suffix):
    number = 1
    while (folder / f"{stem}-{number}{suffix}").exists():
        number += 1
    return f"{stem}-{number}{suffix}"


def settle_after_error(out, row, run=None):
    """After an errored trial its workload may still be running on the guest and would spoil the next trials. Stop this run's own
    programs, by pid, and record them."""
    if not row.get("error"):
        return
    run = run or checked
    clear_orphans(out, run("pidin ar"), run)


def clear_orphans(out, processes, run=None):
    """The interrupted run's own workload may still be running on the guest (a SIGKILLed campaign cannot clean up). Only programs
    started from this run's deployment folder are stopped, by pid; the list is kept in the run folder. Returns a fresh pidin."""
    run = run or checked
    orphans = orphan_pids(processes, deployment_path(out))
    if orphans:
        note = "".join(f"{pid} {program}\n" for pid, program in orphans)
        (out / unused_name(out, "orphans-killed", ".txt")).write_text(note)
        run("; ".join(f"kill -KILL {pid} 2>/dev/null || :" for pid, _ in orphans) + "; sleep 1")
        processes = run("pidin ar")
        if orphan_pids(processes, deployment_path(out)):
            raise ValueError("The interrupted run's workload is still running on the guest after kill -KILL")
    return processes


def archive_interrupted_trial(folder):
    """The guest folder of the trial that was running when the run stopped is archived into its set-aside host folder and removed
    from the guest. A trial that never reached the guest has nothing to archive."""
    note = folder / "guest-trial-dir.txt"
    if not note.is_file():
        return
    remote = note.read_text().strip()
    if chaoslab.remote("test -d " + remote, capture=True).returncode == 0:
        archive_trials([remote], folder / "guest.tar")


def set_aside_deployment(out):
    """A resumed run stages afresh: what the interrupted run left (guest copy and manifest) is archived and renamed, never deleted."""
    gone = chaoslab.remote("test -d " + deployment_path(out), capture=True).returncode != 0
    if not gone and not (out / "deployment.tar").exists():
        archive_deployment(out)
    for name, stem, suffix in (("deployed.json", "deployed.before-resume", ".json"), ("deployment.tar", "deployment.before-resume", ".tar")):
        if (out / name).exists():
            (out / name).rename(out / unused_name(out, stem, suffix))


def parse_repeat(target, text):
    fault, load, jitter = text.split(":")
    if (fault not in [f["id"] for f in target.faults] or load not in [l["id"] for l in target.loads]
            or not jitter.isdigit()):
        raise ValueError("Bad --repeat scenario")
    return {"fault": fault, "load": load, "jitter_us": int(jitter)}


def qualified(target, row):
    """As strict as the original D7 rule, now declared in the rules file: no error or pre-fault stop, any declared
    expect_cause matched, the planted-bug build trips its rule, and every other rule on every build passes."""
    if row.get("error") or row.get("prefault_stops"):
        return False
    for rule in target.rules:
        if "expect_cause" in rule and row.get("actuator_cause") != rule["expect_cause"]:
            return False
    planted = target.roles[row["build"]] == "planted_bug"
    detect = target.detected_by(row["build"]) if planted else None
    return all((row.get(r) == "FAIL") if r == detect else row.get(r) in ("PASS", "N/A") for r in target.rule_ids)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET, help="rules file (default: bundled example)")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--cases", type=int, default=200, help="trials per build")
    parser.add_argument("--repeat", help="replay one scenario FAULT:LOAD:JITTER_US --cases times")
    parser.add_argument("--builds", choices=sorted(SELECTION), default="both")
    parser.add_argument("--resume-run", type=Path, help="continue an interrupted run folder (refused unless it matches exactly)")
    args = parser.parse_args(argv)
    target = rules_module.load(args.target)
    seed = target.campaign["seed"] if args.seed is None else args.seed
    roles = SELECTION[args.builds]
    builds = tuple(b["name"] for b in target.builds if b["role"] in roles)
    if target.frozen_limits and LIMITS_SHA256 != "8d45ec702e3c93fefe7153cf699c7ddfc54fc55ad206eff2ef6e5fe72603d0ec":
        raise ValueError("Frozen specification changed")
    root = Path(os.environ.get("CHAOSLAB_RESULTS", str(ROOT / "results/runs"))).resolve()
    with (root / "phase_c_d7.lock").open("a") as lock, ExitStack() as cleanup:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        resuming = args.resume_run is not None
        out = args.resume_run.resolve() if resuming else Path(
            tempfile.mkdtemp(prefix="supervised_smoke_" if args.smoke else "supervised_d7_", dir=root))
        print(out, flush=True)
        if args.repeat:
            cases = repeat_cases(parse_repeat(target, args.repeat), args.cases)
        elif args.smoke:
            first, last = target.faults[0]["id"], target.faults[-1]["id"]
            cases = [(first, target.loads[0]["id"], 0), (last, target.loads[-1]["id"], target.campaign["jitter_max_us"])]
        else:
            cases = target.scenarios(args.cases, seed)
        limits = LIMITS_SHA256 if target.frozen_limits else None
        guest_cfg = dataclasses.asdict(chaoslab._GUEST)
        if resuming:
            plan = ledger_io.resume_plan(out, target.sha256, seed, cases, builds, limits, guest_cfg)   # reads only
            env_path = out / unused_name(out, "environment.resume", ".json")
        else:
            (out / "rules.toml").write_bytes(target.raw)
            save(out / "predeclared.json", dict(
                builds=list(builds), seed=seed, cases=cases, attempts_per_case=1, target=target.name,
                rules_file=str(args.target), rules_sha256=target.sha256, adapter_level=target.adapter_level,
                roles=target.roles, limits_sha256=limits, guest_config=guest_cfg))
            env_path = out / "environment.json"
        record_environment(env_path)
        env = json.loads(env_path.read_text())
        guest_config.check_environment(chaoslab._GUEST, env)
        check_space(checked("df -k /tmp"))
        processes = checked("pidin ar")
        if resuming:
            processes = clear_orphans(out, processes)
        (out / (unused_name(out, "guest-preflight.resume", ".log") if resuming else "guest-preflight.log")).write_text(processes)
        names = "|".join(re.escape(n) for n in (*target.executables(), *HELPERS))
        if re.search(rf"^\s*\d+\s+/[^ ]*/(?:{names})(?: |$)", processes, re.M):
            raise ValueError("Guest already has a test workload")
        if resuming:   # every check has passed: only now does the run folder change
            for folder in ledger_io.apply_resume(out, plan):
                archive_interrupted_trial(folder)
            set_aside_deployment(out)
        guest = stage(target, out, cleanup)
        script = guest_script.render(target)
        (out / "guest-runner.sh").write_text(script)
        clean = True
        done = set()
        if resuming:
            for row in plan.rows:
                clean &= qualified(target, row)
            done = {(r["build"], r["scenario_id"]) for r in plan.rows}
        prefixes = {build: secrets.token_hex(6) for build in builds}
        with ledger_io.LedgerWriter(out / "results.jsonl", append=resuming) as ledger:
            for build in builds:
                for index, case in enumerate(cases):
                    if (build, index) in done:
                        continue
                    row = trial(target, out, guest, index, build, case, script, prefixes[build])
                    ledger.append(row)
                    clean &= qualified(target, row)
                    settle_after_error(out, row)
        save(out / "completion.json", dict(attempts=len(cases) * len(builds), qualified=clean,
                                           resumed_rows=len(plan.rows) if resuming else 0,
                                           **ledger_io.disk_counts(out),
                                           rules_sha256=target.sha256,
                                           results_sha256=hashlib.sha256((out / "results.jsonl").read_bytes()).hexdigest(),
                                           limits_sha256=LIMITS_SHA256 if target.frozen_limits else None))
        return 0 if clean else 1


def cli(argv=None):
    """Entry point: an interrupt ends with a plain message and status 130; rows already written stay and the run can resume."""
    try:
        return main(argv)
    except KeyboardInterrupt:
        print("interrupted: the rows already written are kept; continue with `chaoslab run --resume` on the same folder",
              file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(cli())
