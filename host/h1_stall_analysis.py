"""Reads a finished heater run made with the stall-logging feeder and applies the reading rule declared before the run (h1_stall_declaration.txt).
Host only; reads saved files; produces no verdict.  usage: h1_stall_analysis.py RUN_FOLDER"""
import json
import re
import sys
import tarfile
from pathlib import Path

LINE = re.compile(r"^WRITE_STALL beat=([0-9]+) ms=([0-9]+\.[0-9]+)$")
TRIP_MS = 25.0


class StallLogError(Exception):
    pass


def parse_stalls(text):
    found, seen = [], set()
    for line in text.splitlines():
        m = LINE.match(line)
        if not m:
            continue
        beat = int(m.group(1))
        if beat in seen:
            raise StallLogError(f"duplicate beat {beat}")
        seen.add(beat)
        found.append((beat, float(m.group(2))))
    return found


def reading(rows, trip_ms=TRIP_MS):
    """rows: dicts with false_trip (bool) and max_stall (ms). The rule declared before the run."""
    tripped = [r for r in rows if r["false_trip"]]
    if not tripped:
        return "NOTHING SHOWN"
    if any(r["max_stall"] < trip_ms for r in tripped):
        return "DOES NOT SUPPORT"
    if any(r["max_stall"] >= trip_ms for r in rows if not r["false_trip"]):
        return "MIXED"
    return "SUPPORTS"


def trial_stalls(run, build, scenario):
    path = Path(run) / "trials" / build / f"{scenario:03d}" / "guest.tar"
    text = ""
    with tarfile.open(path) as tar:
        for member in tar.getmembers():
            if member.name.rsplit("/", 1)[-1] == "feeder.log":
                text += tar.extractfile(member).read().decode(errors="replace")
    return parse_stalls(text)


def main(argv):
    run = Path(argv[1])
    ledger = [json.loads(line) for line in (run / "results.jsonl").read_text().splitlines() if line.strip()]
    for build in ("guard_fast", "guard_slow"):
        rows, out = [], []
        for r in (x for x in ledger if x["build"] == build):
            stalls = trial_stalls(run, build, r["scenario_id"])
            mx = max((ms for _, ms in stalls), default=0.0)
            rows.append({"false_trip": r["no_false_trip"] == "FAIL", "max_stall": mx})
            if r["no_false_trip"] == "FAIL" or (build == "guard_fast" and (mx >= TRIP_MS or r["stop"] != "PASS")) or (build == "guard_slow" and r["stop"] != "FAIL"):
                out.append(f"  scenario {r['scenario_id']} {r['fault']} {r['load']} jitter {r['jitter_us']}: stop {r['stop']} ({r.get('stop_latency_ms')} ms), "
                           f"no_false_trip {r['no_false_trip']}, stalls logged {len(stalls)}, longest {mx:.2f} ms")
        print(f"{build}: {len(rows)} trials, false trips {sum(x['false_trip'] for x in rows)}, trials with a stall >= {TRIP_MS:.0f} ms {sum(x['max_stall'] >= TRIP_MS for x in rows)}; reading by the declared rule: {reading(rows)}")
        print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
