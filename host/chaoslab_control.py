"""Strict parser, fail-closed audit and KVM-run verifier for the /dev/chaoslab control plane."""

import argparse
import json
import re
import sys
from pathlib import Path

from limits import LIMITS_SHA256
import recorder_dump

STATES = {"QUEUED", "RUNNING", "DONE", "FAILED"}
_KV = re.compile(r"^([a-z_]+)=(\S*)$")
_RUN = re.compile(r"^run id=(\d+) cmd=([a-z_]+) state=([A-Z]+) rc=(-?\d+)$")
HANDLER_PRIORITY = 10
HEARTBEAT_CAUSE = 1


def parse_control(text):
    kv, runs = {}, []
    for number, line in enumerate(text.splitlines(), 1):
        if not line:
            continue
        run = _RUN.match(line)
        if run:
            item = {"id": int(run[1]), "cmd": run[2], "state": run[3], "rc": int(run[4])}
            if item["state"] not in STATES:
                raise ValueError(f"Unknown run state on line {number}")
            if any(r["id"] == item["id"] for r in runs):
                raise ValueError(f"Duplicate run id {item['id']}")
            runs.append(item)
            continue
        match = _KV.match(line)
        if not match:
            raise ValueError(f"Malformed control line {number}")
        if match[1] in kv:
            raise ValueError(f"Duplicate key {match[1]}")
        kv[match[1]] = match[2]
    return {"kv": kv, "runs": runs}


def _int(kv, key):
    if key not in kv or not re.fullmatch(r"\d+", kv[key]):
        raise ValueError(f"Missing or non-numeric {key}")
    return int(kv[key])


def audit_control(metrics, sent, handler_priority=HANDLER_PRIORITY):
    kv, runs = metrics["kv"], metrics["runs"]
    fail, inconclusive = [], []
    accepted, malformed = _int(kv, "accepted"), _int(kv, "rejected_malformed")
    unauthorized, rate = _int(kv, "rejected_unauthorized"), _int(kv, "rejected_rate_limited")
    full, dropped = _int(kv, "rejected_queue_full"), _int(kv, "history_dropped")
    if _int(kv, "handler_priority") != handler_priority:
        fail.append("handler is not running at its Tier-4 priority")
    if sent["valid"] != accepted + rate + full:
        fail.append(f"valid attempts {sent['valid']} != accepted {accepted} + rate-limited {rate} + queue-full {full}")
    if sent["malformed"] != malformed:
        fail.append(f"malformed attempts {sent['malformed']} != rejected {malformed}")
    if sent["unauthorized"] != unauthorized:
        fail.append(f"unauthorized attempts {sent['unauthorized']} != rejected {unauthorized}")
    ids = [r["id"] for r in runs]
    if len(runs) != accepted - dropped or ids != list(range(dropped + 1, accepted + 1)):
        fail.append("accepted commands do not map one-to-one onto consecutive run ids")
    if any(r["state"] in ("QUEUED", "RUNNING") for r in runs):
        inconclusive.append("an accepted run has no final outcome yet")
    verdict = "FAIL" if fail else "INCONCLUSIVE" if inconclusive else "PASS"
    return {"verdict": verdict, "reasons": fail + inconclusive,
            "failed_runs": [r["id"] for r in runs if r["state"] == "FAILED"]}


def _results(log, op, uid):
    pattern = re.compile(rf"^CLIENT_RESULT op={op} uid={uid} (.*)$", re.M)
    return [dict(item.split("=") for item in m.group(1).split()) for m in pattern.finditer(log)]


def verify_run(directory, guest_log):
    d = Path(directory)
    checks = {}

    def record(name, ok, detail=""):
        checks[name] = {"verdict": "PASS" if ok else "FAIL", "detail": detail}

    log = Path(guest_log).read_text()
    record("guest_completed", log.count("GUEST_DONE") == 1)
    sent_match = re.fullmatch(r"SENT valid=(\d+) malformed=(\d+) unauthorized=(\d+)\n",
                              (d / "sent.txt").read_text())
    sent = dict(zip(("valid", "malformed", "unauthorized"), map(int, sent_match.groups()))) if sent_match else None
    record("sent_counts_parsed", sent is not None)
    metrics = parse_control((d / "metrics-final.txt").read_text())
    audit = audit_control(metrics, sent) if sent else {"verdict": "FAIL", "reasons": ["no sent counts"]}
    record("counters_balance", audit["verdict"] == "PASS", "; ".join(audit["reasons"]))
    record("no_failed_runs", not audit.get("failed_runs"), str(audit.get("failed_runs")))
    p60 = parse_control((d / "status-p60.txt").read_text())["kv"]
    record("handler_priority_under_priority_60_client", p60.get("handler_priority") == str(HANDLER_PRIORITY),
           p60.get("handler_priority", "missing"))
    record("running_before_commands", parse_control((d / "status-start.txt").read_text())["kv"].get("state") == "RUNNING")
    after = parse_control((d / "status-after.txt").read_text())["kv"]
    record("inject_kill_latched_heartbeat_loss",
           after.get("state") == "SAFE_ESTOP" and after.get("cause") == str(HEARTBEAT_CAUSE), str(after))
    record("cpu_spike_started_two_hogs", "HOGS_RUNNING count=2\n" in log)
    record("load_stop_removed_hogs", "HOGS_AFTER_STOP count=0\n" in log)
    denied = _results(log, "write", "1000")
    record("unauthorized_writes_get_eperm",
           len(denied) == 2 and all(r.get("errno") == "1" and r.get("bytes") == "-1" for r in denied), str(denied))
    nul = [r for r in _results(log, "write", "-1")]
    record("embedded_nul_rejected", len(nul) == 1 and nul[0].get("errno") == "22", str(nul))
    reads = _results(log, "read", "-1") + _results(log, "read", "1000")
    record("reads_terminate_with_data", len(reads) == 3 and all(
        r.get("errno") == "0" and int(r.get("bytes", "0")) > 0 and int(r.get("calls", "0")) >= 1 for r in reads), str(reads))
    bursts = re.findall(r"^BURST \d+ rc=(\d+)$", (d / "bursts.txt").read_text(), re.M)
    record("eight_concurrent_writers_all_answered", len(bursts) == 8, f"{bursts.count('0')} accepted")
    manual_runs = [r["id"] for r in metrics["runs"] if r["cmd"] == "dump" and r["state"] == "DONE"]
    manual_files = sorted(d.glob("manual-*.txt"))
    record("every_dump_run_produced_a_verified_file", len(manual_files) == len(manual_runs) and manual_files and all(
        recorder_dump.verify_dump(recorder_dump.parse_dump(f.read_text()), LIMITS_SHA256)["verdict"] == "PASS"
        for f in manual_files), f"{len(manual_files)} files, {len(manual_runs)} runs")
    trigger = recorder_dump.parse_dump((d / "dump-trigger.txt").read_text())
    fault = re.findall(r"^FAULT_CLOCK hz=(\d+) before=(\d+),(\d+),(\d+) after=(\d+),(\d+),(\d+)$",
                       (d / "rm.log").read_text(), re.M)
    clock = None
    if len(fault) == 1:
        hz, b1, c1, a1, b2, c2, a2 = map(int, fault[0])
        clock = {"hz": hz, "before": (b1, c1, a1), "after": (b2, c2, a2)}
    trigger_verdict = recorder_dump.verify_dump(trigger, LIMITS_SHA256, clock)
    record("trigger_dump_verified", len(fault) == 1 and trigger_verdict["verdict"] == "PASS",
           json.dumps(trigger_verdict["reasons"]))
    record("recorder_file_equals_last_dump", (d / "recorder.txt").read_bytes() == (d / "dump-trigger.txt").read_bytes())
    overall = "PASS" if all(c["verdict"] == "PASS" for c in checks.values()) else "FAIL"
    return {"verdict": overall, "checks": checks, "trigger_latency": trigger_verdict.get("latency")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("directory", type=Path)
    verify.add_argument("--guest-log", type=Path, required=True)
    verify.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        result = verify_run(args.directory, args.guest_log)
    except (ValueError, OSError, KeyError) as error:
        result = {"verdict": "FAIL", "checks": {}, "error": f"{type(error).__name__}: {error}"}
    text = json.dumps(result, indent=2, sort_keys=True, default=str)
    if args.out:
        args.out.write_text(text + "\n")
    for name, check in result["checks"].items():
        print(f"{check['verdict']:4} {name} {check['detail']}")
    print("VERDICT", result["verdict"], result.get("error", ""))
    return 0 if result["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
