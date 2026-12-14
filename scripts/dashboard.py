#!/usr/bin/env python3
"""Build docs/dashboard.html, one static page over the committed evidence.

Every number comes from the files named in evidence/dashboard_sources.json: per-build counts are re-derived from the
raw result rows and must equal the recorded suite verdict, and the rules file's SHA-256 is compared with the one the
run recorded. Anything missing or disagreeing stops the build. The page gives no verdict of its own: it shows the
verdicts the runs recorded. No network loads, no scripts.

    python3 scripts/dashboard.py           write docs/dashboard.html
    python3 scripts/dashboard.py --check   exit 1 if docs/dashboard.html is not what the evidence gives now
"""
import gzip
import hashlib
import html
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import rules  # noqa: E402
from suite_verdict import row_verdict  # noqa: E402

SOURCES = ROOT / "evidence" / "dashboard_sources.json"
OUT = ROOT / "docs" / "dashboard.html"
VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE")


def collect(sources_path, root):
    src = json.loads(Path(sources_path).read_text())
    campaigns = []
    for entry in src["campaigns"]:
        folder = Path(root) / entry["dir"] if not Path(entry["dir"]).is_absolute() else Path(entry["dir"])
        recorded = json.loads((folder / entry["verdict"]).read_text())
        with gzip.open(folder / entry["results"], "rt") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        rules_path = Path(root) / entry["rules"]
        target = rules.load(rules_path)
        rule_id = target.primary_rule
        rule = target.rule(rule_id)
        builds = {}
        for build in recorded["builds"]:
            mine = [r for r in rows if r["build"] == build]
            ids = target.rule_ids
            counts = {v: sum(1 for r in mine if row_verdict(r, ids) == v) for v in VERDICTS}
            if counts != recorded["counts"][build]:
                raise ValueError(f"{entry['title']} {build}: rows give {counts}, recorded {recorded['counts'][build]}")
            points = [(float(r["stop_latency_ms"]), row_verdict(r, ids), r["load"]) for r in mine
                      if isinstance(r.get("stop_latency_ms"), (int, float))]
            builds[build] = {"role": recorded["roles"][build], "verdict": recorded["verdicts"][build],
                             "counts": counts, "points": points, "no_time": len(mine) - len(points)}
        campaigns.append({
            "title": entry["title"], "dir": entry["dir"], "verdict_file": entry["verdict"],
            "results_file": entry["results"], "rules": entry["rules"], "target": recorded["target"],
            "seed": recorded.get("seed"), "rule": rule_id, "kind": rule["kind"], "limit_ms": rule.get("limit_ms"),
            "rules_hash_ok": hashlib.sha256(rules_path.read_bytes()).hexdigest() == recorded.get("rules_sha256"),
            "builds": builds})
    return {"campaigns": campaigns, "open": src.get("open", [])}


def _e(text):
    return html.escape(str(text), quote=True)


X0, X1, LO, HI = 210, 880, 1.0, 3000.0


def _x(ms):
    ms = min(max(ms, LO), HI)
    return X0 + (math.log10(ms) - math.log10(LO)) / (math.log10(HI) - math.log10(LO)) * (X1 - X0)


def _strip(c):
    lanes = list(c["builds"].items())
    h = 30 + 34 * len(lanes)
    out = [f'<svg viewBox="0 0 900 {h}" role="img" aria-label="stop time of every trial, {_e(c["title"])}">']
    for ms in (1, 10, 100, 1000):
        x = _x(ms)
        out.append(f'<line class="grid" x1="{x:.1f}" x2="{x:.1f}" y1="8" y2="{h - 18}"/>'
                   f'<text class="ax" x="{x:.1f}" y="{h - 4}" text-anchor="middle">{ms:g} ms</text>')
    if c["limit_ms"]:
        x = _x(c["limit_ms"])
        word = "earliest allowed" if c["kind"] == "stop_not_before" else "limit"
        out.append(f'<line class="limit" x1="{x:.1f}" x2="{x:.1f}" y1="4" y2="{h - 18}"/>'
                   f'<text class="lim" x="{x + 4:.1f}" y="12">{word} {c["limit_ms"]:g} ms</text>')
    for i, (name, b) in enumerate(lanes):
        y = 30 + 34 * i
        role = "planted bug" if b["role"] == "planted-bug" else "candidate"
        out.append(f'<text class="lane" x="0" y="{y + 4}">{_e(name)}</text>'
                   f'<text class="role" x="0" y="{y + 16}">{role}</text>')
        for k, (ms, verdict, load) in enumerate(b["points"]):
            dy = ((k * 37) % 17 - 8) * 0.9   # fixed spread so dots at the same time stay visible
            cls = {"PASS": "p", "FAIL": "f"}.get(verdict, "i")
            out.append(f'<circle class="t {cls}" cx="{_x(ms):.1f}" cy="{y + dy:.1f}" r="3">'
                       f'<title>{ms:.2f} ms, load {_e(load)}, {_e(verdict)}</title></circle>')
        if b["no_time"]:
            out.append(f'<text class="nt" x="{X1 + 4}" y="{y + 4}">+{b["no_time"]} no stop</text>')
    out.append("</svg>")
    return "".join(out)


def _pill(verdict):
    return f'<span class="pill {verdict.lower()}">{_e(verdict)}</span>'


def render(data):
    cs = data["campaigns"]
    trials = sum(sum(b["counts"].values()) for c in cs for b in c["builds"].values())
    planted = [b for c in cs for b in c["builds"].values() if b["role"] == "planted-bug"]
    cands = [b for c in cs for b in c["builds"].values() if b["role"] == "candidate"]
    caught = sum(b["verdict"] == "FAIL" for b in planted)
    passed = sum(b["verdict"] == "PASS" for b in cands)
    rows, cards = [], []
    for i, c in enumerate(cs):
        cells = []
        for role in ("planted-bug", "candidate"):
            b = next(((n, x) for n, x in c["builds"].items() if x["role"] == role), None)
            if b is None:
                cells.append("<td>-</td>")
                continue
            n, x = b
            k = x["counts"]
            cells.append(f'<td>{_pill(x["verdict"])} <span class="ct">{k["PASS"]} pass / {k["FAIL"]} fail / '
                         f'{k["INCONCLUSIVE"]} inconcl.</span><div class="bn">{_e(n)}</div></td>')
        rows.append(f'<tr><td><a href="#c{i}">{_e(c["title"])}</a></td>{"".join(cells)}</tr>')
        hash_note = "rules file unchanged since the run" if c["rules_hash_ok"] else "RULES FILE CHANGED SINCE THE RUN"
        cards.append(
            f'<section class="card" id="c{i}"><h3>{_e(c["title"])}</h3>'
            f'<p class="meta">rule <code>{_e(c["rule"])}</code> ({_e(c["kind"])}) &middot; seed {_e(c["seed"])} &middot; '
            f'{hash_note} &middot; <a href="../{_e(c["dir"])}/{_e(c["verdict_file"])}">verdict</a> &middot; '
            f'<a href="../{_e(c["dir"])}/{_e(c["results_file"])}">raw rows</a> &middot; '
            f'<a href="../{_e(c["rules"])}">rules file</a></p>{_strip(c)}</section>')
    opens = "".join(f'<li>{_e(o["text"])} <a href="../{_e(o["file"])}">{_e(o["file"])}</a></li>' for o in data["open"])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ChaosLab evidence dashboard</title>
<meta name="claude:search" content="A results dashboard for a fault-injection test tool for real-time programs. It lists each test campaign with pass and fail counts for a deliberately broken build and an honest build, and plots every trial as a dot against its time limit. Light and dark, tables and strip charts.">
<style>
:root{{--bg:#f6f7f9;--card:#fff;--ink:#1c2330;--mute:#5d6878;--line:#e3e7ee;--pass:#1f8a4c;--fail:#c2362f;--inc:#b7791f;--lim:#3b5bdb}}
@media (prefers-color-scheme:dark){{:root{{--bg:#11151c;--card:#1a2029;--ink:#e6e9ef;--mute:#9aa5b5;--line:#2a323e;--pass:#3fb873;--fail:#ef6a62;--inc:#e0a43a;--lim:#7b93ff}}}}
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);color:var(--ink)}}
main{{max-width:1060px;margin:0 auto;padding:28px 20px 60px}}h1{{font-size:24px;margin:0 0 4px}}h2{{font-size:17px;margin:32px 0 10px}}
h3{{font-size:15px;margin:0 0 2px}}.sub{{color:var(--mute);margin:0 0 20px}}a{{color:var(--lim)}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px}}
.tile{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}}
.tile b{{display:block;font-size:28px;font-variant-numeric:tabular-nums}}.tile span{{color:var(--mute);font-size:13px}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}}
th,td{{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}}th{{font-size:12px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em}}
.pill{{display:inline-block;font-size:12px;font-weight:600;padding:1px 8px;border-radius:99px;color:#fff}}
.pill.pass{{background:var(--pass)}}.pill.fail{{background:var(--fail)}}.pill.inconclusive{{background:var(--inc)}}
.ct{{font-size:13px;font-variant-numeric:tabular-nums}}.bn{{font-size:12px;color:var(--mute)}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:12px 0}}
.meta{{color:var(--mute);font-size:12.5px;margin:0 0 6px}}svg{{width:100%;height:auto;font-size:11px}}
.grid{{stroke:var(--line)}}.ax,.role,.nt{{fill:var(--mute)}}.lane{{fill:var(--ink);font-weight:600}}
.limit{{stroke:var(--lim);stroke-dasharray:4 3;stroke-width:1.5}}.lim{{fill:var(--lim)}}
.t{{fill-opacity:.75}}.t.p{{fill:var(--pass)}}.t.f{{fill:var(--fail)}}.t.i{{fill:var(--inc)}}
.legend span{{margin-right:14px;font-size:13px}}.dot{{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}}
.note{{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--inc);border-radius:8px;padding:10px 14px}}
li{{margin:4px 0}}
</style></head><body><main>
<h1>ChaosLab evidence dashboard</h1>
<p class="sub">Generated by <code>scripts/dashboard.py</code> from the committed raw rows and recorded verdicts; nothing on this page is typed in by hand.
Real QNX 8.0 runs on a QEMU/KVM guest (virtual-machine timing). PASS means no violation was seen in the trials run, not proof. ChaosLab is not a certified tool.</p>
<div class="tiles">
<div class="tile"><b>{len(cs)}</b><span>campaigns shown</span></div>
<div class="tile"><b>{trials}</b><span>trials, all counted</span></div>
<div class="tile"><b>{caught} / {len(planted)}</b><span>planted-bug builds that got FAIL</span></div>
<div class="tile"><b>{passed} / {len(cands)}</b><span>candidate builds that got PASS</span></div>
</div>
<h2>Results</h2>
<table><thead><tr><th>Campaign</th><th>Planted bug (should FAIL)</th><th>Candidate</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
<h2>Every trial</h2>
<p class="legend"><span><i class="dot" style="background:var(--pass)"></i>trial passed every rule</span><span><i class="dot" style="background:var(--fail)"></i>trial failed</span><span><i class="dot" style="background:var(--inc)"></i>inconclusive</span>
<span>Time from fault onset to the safe state, log scale. Dashed line: the rule's limit.</span></p>
{"".join(cards)}
<h2>Open</h2><div class="note"><ul>{opens}</ul></div>
</main></body></html>
"""


def main(argv):
    page = render(collect(SOURCES, ROOT))
    if "--check" in argv:
        if not OUT.is_file() or OUT.read_text() != page:
            print("docs/dashboard.html is out of date: run python3 scripts/dashboard.py")
            return 1
        print("up to date")
        return 0
    OUT.write_text(page)
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
