"""Score native observations of the independently owned simulated interlock."""
import argparse
import json
from pathlib import Path

from limits import LIMITS_SHA256, R1_MS


def assess(row):
    result = {"limits_sha256": LIMITS_SHA256, "verdict": "INCONCLUSIVE"}

    def outcome(verdict, reason):
        return {**result, "verdict": verdict, "reason": reason}

    try:
        mode = row["mode"]
        expected = {"freeze": "HEARTBEAT", "kill": "HEARTBEAT",
                    "starve": "HEARTBEAT", "command": "COMMAND"}[mode]
        times = [row[key] for key in ("fault_before_ns", "fault_after_ns", "decision_before_ns",
                                     "decision_after_ns", "observed_before_ns", "observed_after_ns",
                                     "release_before_ns")]
        before, after, decision_lo, decision_hi, observed_lo, observed_hi, release = times
        if any(type(value) is not int or value <= 0 for value in times):
            return outcome("INCONCLUSIVE", "Invalid required guest timestamps")
        if row["before_state"] != "RUNNING" or row["observed_state"] != "SAFE_ESTOP":
            return outcome("INCONCLUSIVE", "Running-to-E-stop observation incomplete")
        if (row["supervisor_pid"] == row["robot_pid"] or
                row["output_owner_pid"] != row["supervisor_pid"]):
            return outcome("INCONCLUSIVE", "Output was not observed from an independent owner")
        if not (before <= after <= decision_lo <= decision_hi <= observed_hi and
                after <= observed_lo <= observed_hi):
            return outcome("INCONCLUSIVE", "Fault, decision and actuator brackets disagree")
        lower = decision_lo - after
        upper = observed_hi - before
        result.update(lower_ms=lower / 1e6, upper_ms=upper / 1e6)
        limit = round(R1_MS * 1e6)
        if lower > limit:
            return outcome("FAIL", "Confirmed FTTI overrun")
        if row["final_state"] != "SAFE_ESTOP":
            return outcome("FAIL", "Interlock did not stay latched")
        if row["cause"] != expected:
            return outcome("FAIL", "Unexpected independent stop cause")
        if (row["held_verified"] is not True or observed_hi >= release
                or (mode in {"freeze", "starve"} and release - after < 300_000_000)):
            return outcome("INCONCLUSIVE", "No confirmed actuator observation inside fault hold")
        if upper > limit:
            return outcome("INCONCLUSIVE", "Onset and observation uncertainty crosses FTTI")
        return outcome("PASS", "Independent actuator latched within the FTTI during the fault")
    except (KeyError, TypeError):
        return outcome("INCONCLUSIVE", "Required supervision evidence missing")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", nargs="+", type=Path)
    args = parser.parse_args()
    statuses = []
    for path in args.log:
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.startswith('{"mode"')]
        row = rows[0] if len(rows) == 1 else {}
        result = assess(row)
        statuses.append(result["verdict"])
        print(json.dumps({"path": str(path), **row, **result}))
    return 1 if "FAIL" in statuses else 2 if "INCONCLUSIVE" in statuses else 0


if __name__ == "__main__":
    raise SystemExit(main())
