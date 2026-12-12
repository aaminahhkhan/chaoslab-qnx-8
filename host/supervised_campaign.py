"""Run the predeclared supervised motor campaign on the dedicated local KVM guest."""
import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import shlex
import subprocess
import tarfile
import tempfile

import chaoslab
from guest_storage import archive_deployment, archive_trials, check_space, deployment_path
from limits import LIMITS_SHA256, ROOT, R1_MS
from matrix import LOADS, evaluate, scenarios
from run_fingerprint import record_environment
from supervised_evidence import stop_bounds

def save(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")

def checked(command):
    reply = chaoslab.remote(command, capture=True)
    reply.check_returncode()
    return reply.stdout

def stage(output, cleanup):
    guest = deployment_path(output)
    checked("mkdir " + guest)
    cleanup.callback(archive_deployment, output)
    inputs = {name: (ROOT / "target" / (name + ".c"), []) for name in
              ("nav", "safety_supervisor", "inject", "hog_ms", "load_marker", "injector_lease")}
    inputs["d7_actuator"] = (ROOT / "target/tests/d7_actuator.c", [])
    for name, stale in (("motor_buggy", 100), ("motor_fixed", 30)):
        inputs[name] = (ROOT / "target/motor_watchdog_v2.c", [f"-DSTALE_TIMEOUT_MS={stale}"])
    manifest = {}
    for name, (source, flags) in inputs.items():
        binary = output / name
        command = ["qcc", "-Vgcc_ntox86_64", "-Wall", "-Wextra", "-Werror", "-O2",
                   "-I"+str(ROOT/"target"), *flags, "-o", str(binary), str(source)]
        subprocess.run(command, check=True, timeout=45)
        data = binary.read_bytes()
        path = guest + "/" + name
        subprocess.run(chaoslab.SSH+[f"cat > {path} && chmod 700 {path}"], input=data, check=True, timeout=15)
        if subprocess.check_output(chaoslab.SSH+["cat "+path], timeout=15) != data:
            raise ValueError("Deployment byte mismatch: "+name)
        manifest[name] = {"command":command, "sha256":hashlib.sha256(data).hexdigest()}
    save(output/"deployed.json", manifest)
    return guest

def classify(lo, hi):
    limit = R1_MS * 1e6
    return "FAIL" if lo > limit else "PASS" if hi <= limit else "INCONCLUSIVE"

def trial(output, guest, index, build, spec, script, prefix):
    fault, load, jitter = spec
    priority, copies = LOADS[load]
    work = output/"trials"/build/f"{index:03d}"
    work.mkdir(parents=True)
    remote = f"/tmp/chaoslab-matrix-{prefix}-{index}"
    row = dict(scenario_id=index, build=build, fault=fault, load=load, jitter_us=jitter,
               limits_sha256=LIMITS_SHA256, guest_trial_dir=remote, R1="INCONCLUSIVE",
               R2="INCONCLUSIVE" if copies else "N/A", actuator_R1="INCONCLUSIVE")
    args = shlex.join([remote, guest, build, fault, str(jitter), str(priority), str(copies), secrets.token_hex(8)])
    try:
        check_space(checked("df -k /tmp"))
        reply = chaoslab.remote(f"sh -c {shlex.quote(script)} trial {args}", capture=True, timeout=22)
        terminal=reply.stdout+reply.stderr
        (work/"terminal.log").write_text(terminal)
        archive_trials([remote], work/"guest.tar")
        reply.check_returncode()
        with tarfile.open(work/"guest.tar") as archive:
            raw=archive.extractfile(remote.split("/")[-1]+"/motor.csv").read().decode("ascii")
        (work/"motor.csv").write_text(raw)
        result=evaluate(raw,terminal,copies)
        clocks=stop_bounds(raw,terminal)
        save(work/"clocks.json",clocks)
        latch=clocks["actuator"]
        motor=clocks["motor"][0]
        row.update(result)
        row["R1"]=classify(min(motor["mono_ns"][0],motor["cycle_ns"][0]),
                           max(motor["mono_ns"][1],motor["cycle_ns"][1]))
        row["actuator_R1"]=classify(min(latch["mono_ns"][0],latch["cycle_ns"][0]),
                                   max(clocks["actuator_observation_upper_ns"],latch["cycle_ns"][1]))
        if result["R1"] not in ("PASS","FAIL") or result["error"]:
            row["R1"]="INCONCLUSIVE"
        row["actuator_cause"]=clocks["actuator_cause"]
        row["actuator_upper_ms"]=clocks["actuator_observation_upper_ns"]/1e6
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, tarfile.TarError) as error:
        row["error"]=str(error)
    return row

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--cases", type=int, default=200, help="trials per build")
    parser.add_argument("--builds", choices=("both","buggy","fixed"), default="both")
    args=parser.parse_args()
    builds={"both":("motor_buggy","motor_fixed"),"buggy":("motor_buggy",),"fixed":("motor_fixed",)}[args.builds]
    if (chaoslab.QIP,os.environ.get("QPORT")) != ("127.0.0.1","2226"):
        raise SystemExit("Dedicated local guest required")
    if LIMITS_SHA256!="8d45ec702e3c93fefe7153cf699c7ddfc54fc55ad206eff2ef6e5fe72603d0ec":
        raise ValueError("Frozen specification changed")
    root=Path(os.environ.get("CHAOSLAB_RESULTS",str(ROOT/"results/runs"))).resolve()
    with (root/"phase_c_d7.lock").open("a") as lock, ExitStack() as cleanup:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        out=Path(tempfile.mkdtemp(prefix="supervised_smoke_" if args.smoke else "supervised_d7_",dir=root))
        print(out,flush=True)
        cases=scenarios(args.cases,args.seed) if not args.smoke else [("kill","none",0),("freeze","p49x2",9900)]
        save(out/"predeclared.json",dict(builds=list(builds),seed=args.seed,cases=cases,
                                       attempts_per_case=1, limits_sha256=LIMITS_SHA256))
        record_environment(out/"environment.json")
        env=json.loads((out/"environment.json").read_text())
        if not env["accelerator"]["enabled"] or env["accelerator"]["vcpus"]!=2:
            raise ValueError("Requires two-vCPU KVM")
        check_space(checked("df -k /tmp"))
        processes=checked("pidin ar")
        (out/"guest-preflight.log").write_text(processes)
        import re
        if re.search(r"^\s*\d+\s+/[^ ]*/(?:motor_[^ /]+|nav|safety_supervisor|robot_sim|hog_ms)(?: |$)",processes,re.M):
            raise ValueError("Guest already has a test workload")
        guest=stage(out, cleanup)
        script=(ROOT/"scripts/d7_guest.sh").read_text()
        (out/"guest-runner.sh").write_text(script)
        clean=True
        with (out/"results.jsonl").open("x", buffering=1) as ledger:
            for build in builds:
                prefix=secrets.token_hex(6)
                for index,case in enumerate(cases):
                    row=trial(out,guest,index,build,case,script,prefix)
                    print(json.dumps(row),file=ledger,flush=True)
                    clean &= (row["R1"]==("FAIL" if build=="motor_buggy" else "PASS") and
                              row["R2"] in ("PASS","N/A") and row["actuator_R1"]=="PASS" and
                              row.get("actuator_cause")==2 and not row.get("prefault_stops") and not row.get("error"))
        save(out/"completion.json",dict(attempts=len(cases)*len(builds), qualified=clean, limits_sha256=LIMITS_SHA256))
        return 0 if clean else 1

if __name__=="__main__":
    raise SystemExit(main())
