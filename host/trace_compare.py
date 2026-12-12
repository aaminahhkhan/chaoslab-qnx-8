"""Compare traced and untraced replays using the same staged QNX binaries."""

import argparse
import json
import platform
import subprocess
from pathlib import Path
import uuid

from matrix import LOADS, chaoslab, run_trial
from limits import LIMITS_SHA256
from run_fingerprint import record_environment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("example", type=Path)
    parser.add_argument("--helpers", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--pairs", type=int, default=3)
    parser.add_argument("--launcher", choices=("default", "fifo51"), default="default")
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("--pairs must be positive")
    example = json.loads(args.example.read_text())
    if (example.get("build") != "motor_watchdog_v2" or example.get("load") not in LOADS
            or example["load"] == "none" or example.get("fault") not in {"kill", "freeze"}
            or type(example.get("jitter_us")) is not int or not 0 <= example["jitter_us"] <= 9900):
        parser.error("expected a valid loaded Watchdog V2 counterexample")
    args.out.mkdir(parents=True, exist_ok=False)
    guest_info = chaoslab.remote("uname -a; pidin info; df -k /tmp", capture=True)
    guest_info.check_returncode()
    (args.out / "environment.txt").write_text(platform.platform() + "\n" + guest_info.stdout)
    record_environment(args.out / "environment.json")
    (args.out / "comparison.json").write_text(json.dumps(
        {"example": example, "helpers": args.helpers, "pairs": args.pairs, "limits_sha256": LIMITS_SHA256,
         "environment": "environment.json",
         "launcher": args.launcher, "order": "off/on, then on/off, alternating"}, indent=2))
    prefix = f"/tmp/chaoslab-trace-pair-{uuid.uuid4().hex[:12]}"
    with (args.out / "results.jsonl").open("w") as stream:
        for pair in range(args.pairs):
            order = (False, True) if pair % 2 == 0 else (True, False)
            for traced in order:
                label = f"{pair + 1:02}-{'on' if traced else 'off'}"
                directory = args.out / label
                try:
                    result = run_trial(example["build"], example["fault"], example["load"],
                                       example["jitter_us"], directory, f"{prefix}-{label}",
                                       args.helpers, candidate=True, scheduler=traced,
                                       launcher_fifo=args.launcher == "fifo51")
                except (ValueError, OSError, subprocess.SubprocessError) as exc:
                    result = {"R1": "ERROR", "R2": "ERROR", "error": str(exc)}
                record = json.dumps(dict(trial=label, trace=traced, limits_sha256=LIMITS_SHA256, **result))
                print(record, file=stream, flush=True)
                print(record, flush=True)


if __name__ == "__main__":
    main()
