"""Compile and run isolated QNX mutation/control pairs in one dedicated KVM session."""
import csv
from contextlib import ExitStack
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile

import chaoslab
from guest_storage import check_space
from limits import LIMITS_SHA256, ROOT
from matrix import run_trial
from run_fingerprint import record_environment
from supervised_campaign import checked, save, stage

SOURCE = ROOT / "target"
TESTS = SOURCE / "tests"
BASE = (SOURCE / "motor_watchdog_v2.c").read_text()
MUTATIONS = {
    "M2": ("    g_last_cmd = t;", """    pthread_mutex_unlock(&g_state_mutex);
    g_last_cmd = t;
    pthread_mutex_lock(&g_state_mutex);"""),
    "M3": ("if (g_last_cmd && checked - g_last_cmd >= STALE_NS)\n        stop_motor();", "(void)checked;"),
    "M4": ("#define RESUME_AFTER  5", "#define RESUME_AFTER  1"),
    "M5": ("            stop_motor();\n            pthread_mutex_unlock(&g_state_mutex);\n            log_ev",
           "            pthread_mutex_unlock(&g_state_mutex);\n            log_ev"),
    "M7": ("#define MOTOR_PRIO    50", "#define MOTOR_PRIO    40"),
    "M8": ("    int failed = ferror(f);", """    deadline_pulse_t delay;
    if (deadline_pulse_open(&delay) || wait_for_pulse_deadline(&delay, now_ns() + 350000000))
        return -1;
    deadline_pulse_close(&delay);
    int failed = ferror(f);"""),
    "M9": ("command->t_send_ns > t || accepted_at - command->t_send_ns >= STALE_NS", "command->t_send_ns > t"),
    "M10": ("    g_fresh = 0;\n}", "}"),
}

def change(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Mutation source location is missing or ambiguous")
    return text.replace(old,new)

def compile_case(out, guest, mode, mutant):
    label = mode + ("_mutant" if mutant else "_control")
    work = out / label
    work.mkdir()
    for header in SOURCE.glob("*.h"):
        shutil.copyfile(header,work/header.name)
    source = BASE
    if mutant and mode in MUTATIONS:
        source = change(source,*MUTATIONS[mode])
    if mutant and mode == "command_lock_regression":
        start = source.index("static int accept_command(")
        end = source.index("int main(", start)
        body = source[start:end]
        body = body.replace("pthread_mutex_lock(&g_state_mutex);", "")
        body = body.replace("pthread_mutex_unlock(&g_state_mutex);", "")
        source = source[:start] + body + source[end:]
    if mutant and mode=="M6":
        header=work/"chaos_proto.h"
        header.write_text(change(header.read_text(),"clock_gettime(CLOCK_MONOTONIC,","clock_gettime(CLOCK_REALTIME,"))
    unit=work/"motor_under_test.c"
    unit.write_text(source)
    flags=[]
    if mode=="M2":
        unit=TESTS/"p7_write_ownership.c"
        flags=["-Wl,--wrap=pthread_mutex_lock", "-Wl,--wrap=pthread_mutex_unlock"]
    elif mode == "command_lock_regression":
        unit = TESTS / "p7_update_lock.c"
    elif mode in ("M5","M6","M8"):
        unit=TESTS/"p7_native.c"
        flags=["-Wl,--wrap=clock_gettime", f'-DLOG_PATH="{guest}/{label}.csv"']
    elif mode=="M7":
        flags=["-DWATCHDOG_PRIO=50"]
    binary=work/label
    command=["qcc","-Vgcc_ntox86_64","-Wall","-Wextra","-Werror","-O2","-I"+str(work),*flags,
             "-o",str(binary),str(unit)]
    subprocess.run(command,check=True,timeout=45)
    data=binary.read_bytes()
    remote=guest+"/"+label
    subprocess.run(chaoslab.SSH+[f"cat > {remote} && chmod 700 {remote}"],input=data,check=True,timeout=12)
    if subprocess.check_output(chaoslab.SSH+["cat "+remote],timeout=12)!=data:
        raise ValueError("Binary deployment mismatch")
    save(work/"build.json",dict(command=command,sha256=hashlib.sha256(data).hexdigest(),limits_sha256=LIMITS_SHA256))
    return label

def command_trial(guest,label,work):
    command = f"""set -e
{guest}/{label} > {guest}/{label}.log 2>&1 &
motor=$!
trap 'kill -KILL "$motor" 2>/dev/null || :' EXIT
sleep 1
{guest}/command
{guest}/inject shutdown
wait "$motor"
trap - EXIT
cat {guest}/{label}.log
echo BEGIN_MOTOR_CSV
cat /tmp/motor.csv"""
    reply=chaoslab.remote(command,capture=True,timeout=12)
    (work/"terminal.log").write_text(reply.stdout+reply.stderr)
    reply.check_returncode()
    terminal,trace=reply.stdout.split("BEGIN_MOTOR_CSV\n")
    events=list(csv.DictReader(io.StringIO(trace)))
    if re.findall(r"motor replied: status=0 value=(\d+)",terminal)!=[str(len(events))]:
        raise ValueError("Incomplete command fixture export")
    expired=re.findall(r"^expired_reply=(\d+)$",terminal,re.M)
    if len(expired)!=1:
        raise ValueError("Missing or duplicate command status")
    seq=None
    for row in events:
        if row["event"]=="CMD_RX":
            seq=int(row["a"])
        if row["event"]=="RESUME":
            return dict(expired_reply=int(expired[0]),first_resume=seq)
    raise ValueError("Missing resume")

def m7_rules(evidence):
    """M7 is scored by R1 and R2, and R2 must include main-loop wake lateness evidence."""
    rules = [evidence["R1"], evidence["R2"]]
    if evidence["error"] or evidence["max_main_late_ms"] is None or any(v not in ("PASS", "FAIL") for v in rules):
        raise ValueError("Incomplete raw rules or missing main-loop evidence: " + str(evidence))
    return rules

def observe(out, guest, mode, label, index, prefix):
    work=out/label
    if mode in ("M3","M7"):
        load="none" if mode=="M3" else "p49x2"
        evidence=run_trial(label,"freeze",load,0 if mode=="M3" else 9900,work/"trial",
                           f"/tmp/chaoslab-matrix-{prefix}-{index}",guest,candidate=True)
        raw=(work/"trial/terminal.log").read_text()
        if mode=="M7":
            expected=40 if label.endswith("_mutant") else 50
            if (re.findall(r"^motor scheduling: FIFO priority=(\d+)$",raw,re.M)!=[str(expected)]
                    or re.findall(r"^motor watchdog scheduling: FIFO priority=(\d+)$",raw,re.M)!=["50"]):
                raise ValueError("Effective startup priorities differ from the declared mutation")
        if mode=="M7":
            rules=m7_rules(evidence)
        else:
            rules=[evidence["R1"]]
            if evidence["error"] or any(v not in ("PASS","FAIL") for v in rules):
                raise ValueError("Incomplete raw rules: "+str(evidence))
        return ("FAIL" if "FAIL" in rules else "PASS"), evidence
    if mode in ("M4","M9","M10"):
        data=command_trial(guest,label,work)
        ok=data["expired_reply"]==1 if mode=="M9" else data["first_resume"]==7
        return ("PASS" if ok else "FAIL"),data
    cmd=guest+"/"+label+("" if mode in ("M2", "command_lock_regression") else " "+mode)
    reply=chaoslab.remote(cmd,capture=True,timeout=10)
    data=reply.stdout+reply.stderr
    (work/"terminal.log").write_text(data)
    markers={"command_lock_regression":r"deadline_updated=1 completed_while_locked=[01]",
             "M2":r"deadline_updated=1 wrote_while_peer_owned_mutex=[01]",
             "M5":r"timer_error=[1-9][0-9]* stopped=[01]",
             "M6":r"simulated_realtime_step_ns=1000000000 deadline_clock_delta_ns=\d+",
             "M8":r"records=1 export_elapsed_ns=\d+"}
    if len(re.findall("^"+markers[mode]+"$",data,re.M))!=1 or reply.returncode not in (0,1):
        raise ValueError("Native fixture did not reach its measurement")
    return ("FAIL" if reply.returncode else "PASS"),{"exit":reply.returncode,"output":data.strip()}

def main():
    if (chaoslab.QIP,os.environ.get("QPORT"))!=("127.0.0.1","2226"):
        raise ValueError("Dedicated local QNX guest required")
    results=Path(os.environ.get("CHAOSLAB_RESULTS",str(ROOT/"results/runs"))).resolve()
    with (results/"phase_c_d7.lock").open("a") as lock, ExitStack() as cleanup:
        fcntl.flock(lock,fcntl.LOCK_EX)
        out=Path(tempfile.mkdtemp(prefix="p7_supervised_",dir=results))
        print(out,flush=True)
        record_environment(out/"environment.json")
        accelerator=json.loads((out/"environment.json").read_text())["accelerator"]
        if not accelerator["enabled"] or accelerator["vcpus"]!=2:
            raise ValueError("Requires two-vCPU KVM")
        check_space(checked("df -k /tmp"))
        guest=stage(out, cleanup)
        command=out/"command"
        subprocess.run(["qcc","-Vgcc_ntox86_64","-Wall","-Wextra","-Werror","-O2","-I"+str(SOURCE),
                        "-o",str(command),str(TESTS/"p7_commands.c")],check=True)
        data=command.read_bytes()
        subprocess.run(chaoslab.SSH+[f"cat > {guest}/command && chmod 700 {guest}/command"],input=data,check=True)
        if subprocess.check_output(chaoslab.SSH+["cat "+guest+"/command"],timeout=12)!=data:
            raise ValueError("Command helper deployment mismatch")
        prefix=secrets.token_hex(6)
        all_detected=True
        with (out/"results.jsonl").open("x",buffering=1) as ledger:
            cases = [f"M{i}" for i in range(2, 11)] + ["command_lock_regression"]
            for number, mode in enumerate(cases, 2):
                row={"mutation":mode,"limits_sha256":LIMITS_SHA256}
                for index,(role,mutant) in enumerate((("mutant",True),("control",False))):
                    try:
                        label=compile_case(out,guest,mode,mutant)
                        verdict,evidence=observe(out,guest,mode,label,number*2+index,prefix)
                        row[role]={"verdict":verdict,"evidence":evidence}
                    except (OSError,ValueError,subprocess.SubprocessError) as error:
                        row[role]={"verdict":"INCONCLUSIVE","error":str(error)}
                pair=(row["control"]["verdict"],row["mutant"]["verdict"])
                row["status"]={("PASS","FAIL"):"DETECTED",("PASS","PASS"):"SURVIVED"}.get(pair,"INCONCLUSIVE")
                all_detected &= row["status"]=="DETECTED"
                print(json.dumps(row),file=ledger,flush=True)
        return 0 if all_detected else 1

if __name__=="__main__":
    raise SystemExit(main())
