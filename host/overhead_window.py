"""Three analyses of an overhead run whose last blocks may have been disturbed, plus a rerun of those blocks (declared in
evidence/s4/declaration_window_rerun.json). Nothing is dropped: A is the original as run, B the original blocks before the
disturbed ones, C = B plus the rerun of the disturbed blocks. Errored trials are counted in every analysis that contains them,
and any error keeps the verdict at INCONCLUSIVE (the declared rule). Uses recorder_overhead.analyze unchanged."""
import json
import re
import sys
from pathlib import Path

import recorder_overhead as ro
from dual_clock import ClockStamp, latency_bounds
from limits import R1_MS


def split_raw(text):
    trials = ro.parse_trials("\n".join(l for l in text.splitlines() if l.startswith("TRIAL variant")))
    errors = []
    for line in text.splitlines():
        match = re.match(r"TRIAL_ERROR variant=(\w+) index=(\d+)", line)
        if match:
            errors.append({"variant": match.group(1), "index": int(match.group(2))})
    return trials, errors


def _one(name, trials, errors):
    result = ro.analyze(trials, R1_MS)
    verdict = result["verdict"] if result["verdict"] == "FAIL" else ("INCONCLUSIVE" if errors else result["verdict"])
    return {"name": name, "n": {k: v["n"] for k, v in result["variants"].items()}, "errors": len(errors), "verdict": verdict,
            "on_minus_off_ci_ms": result["comparisons"]["on"], "ring_minus_off_ci_ms": result["comparisons"]["ring"],
            "notes": result["notes"]}


def low_latency(trials, below_ms=22.0):
    found = []
    for t in trials:
        low, high = latency_bounds(ClockStamp(*t["before"]), ClockStamp(*t["after"]), ClockStamp(*t["stop"]), t["hz"])["mono_ns"]
        mid = (low + high) / 2e6
        if mid < below_ms:
            found.append({"variant": t["variant"], "index": t["index"], "stop_ms": round(mid, 2)})
    return found


def analyses(original, rerun, first_block):
    orig_trials, orig_errors = original
    rerun_trials, rerun_errors = rerun
    keep = [t for t in orig_trials if t["index"] < first_block]
    keep_errors = [e for e in orig_errors if e["index"] < first_block]
    window = [t for t in orig_trials if t["index"] >= first_block]
    return {
        "A_original_all": _one("original, all blocks", orig_trials, orig_errors),
        "B_original_before_window": _one(f"original, blocks before {first_block}", keep, keep_errors),
        "C_before_window_plus_rerun": _one("B plus the rerun", keep + rerun_trials, keep_errors + rerun_errors),
        "original_window_alone": _one("original blocks from the window", window, [e for e in orig_errors if e["index"] >= first_block]),
        "rerun_alone": _one("rerun alone", rerun_trials, rerun_errors),
        "stop_below_22_ms": {"original_before_window": low_latency(keep), "original_window": low_latency(window),
                             "rerun": low_latency(rerun_trials)},
    }


def main(argv):
    if len(argv) != 5:
        print("usage: overhead_window.py ORIGINAL_TRIALS.raw RERUN_TRIALS.raw FIRST_BLOCK OUT.json", file=sys.stderr)
        return 2
    result = analyses(split_raw(Path(argv[1]).read_text()), split_raw(Path(argv[2]).read_text()), int(argv[3]))
    Path(argv[4]).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "stop_below_22_ms"}, indent=1, sort_keys=True)[:1200])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
