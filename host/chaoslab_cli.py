"""chaoslab run --suite safety --seed N --out DIR

Starts the guest checks (supervised campaign), writes the per-build verdicts and exits:
  0 every selected build PASS      1 any FAIL      2 any INCONCLUSIVE (and no FAIL)
  3 infrastructure error (guest unavailable, incomplete or unreadable ledger, bad arguments)
A PASS means no violation in the trials run. It is not a proof."""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import evidence_report
import liveview
import suite_verdict
import timeline
import rules as rules_module
from limits import ROOT

ROLE_CHOICES = {"both": ("planted_bug", "candidate"), "buggy": ("planted_bug",), "fixed": ("candidate",)}


def _frame(run_dir, target, color):
    snap = liveview.snapshot(run_dir, target)
    return liveview.render(snap, target, color=color), snap["complete"]


def _show(text, tty, last):
    """Redraw in place on a terminal; on a pipe print a frame only when something changed."""
    if text != last:
        print(("\x1b[H\x1b[J" if tty else "") + text, flush=True)
    return text


def _follow(proc, out, target, interval):
    tty, last = sys.stdout.isatty(), None
    while proc.poll() is None:
        try:
            last = _show(_frame(_find_run(out), target, tty)[0], tty, last)
        except (suite_verdict.InfraError, OSError):
            pass  # the run directory does not exist yet
        time.sleep(interval)
    try:
        _show(_frame(_find_run(out), target, tty)[0], tty, last)
    except (suite_verdict.InfraError, OSError):
        pass


def _live(args):
    try:
        run_dir = _find_run(args.run)
        if not (run_dir / "predeclared.json").is_file():
            raise suite_verdict.InfraError(f"{run_dir} is not a campaign directory (no predeclared.json)")
        target = rules_module.for_run(run_dir)[0]
        if args.web:
            import liveweb
            server = liveweb.make_server(run_dir, target, port=args.port)
            print(f"live view on http://127.0.0.1:{server.server_address[1]}/ (read-only; Ctrl-C to stop)", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            return 0
        tty, last = sys.stdout.isatty(), None
        while True:
            text, complete = _frame(run_dir, target, tty)
            last = _show(text, tty, last)
            if args.once or complete:
                return 0
            time.sleep(args.interval)
    except (OSError, ValueError, rules_module.RulesError, suite_verdict.InfraError) as error:
        print("INFRASTRUCTURE ERROR:", error)
        return 3


def _find_run(out):
    """The run folder: `out` itself, or the one campaign run inside a --out folder."""
    out = Path(out)
    is_run = lambda p: (p / "predeclared.json").is_file() or (p / "results.jsonl").is_file()   # noqa: E731
    if is_run(out):
        return out
    if not out.is_dir():
        raise suite_verdict.InfraError(f"{out} is not a campaign run folder")
    runs = [p for p in out.iterdir() if is_run(p)]
    if len(runs) != 1:
        raise suite_verdict.InfraError(f"Expected exactly one campaign run under {out}, found {len(runs)}")
    return runs[0]


def _report(args):
    try:
        report = evidence_report.build_report(_find_run(args.run), args.cases)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "report.md").write_text(report["markdown"])
        (args.out / "report.json").write_text(json.dumps(report["data"], indent=2, sort_keys=True) + "\n")
    except (suite_verdict.InfraError, OSError, ValueError, KeyError) as error:
        print("INFRASTRUCTURE ERROR:", error)
        return 3
    print("report written:", args.out / "report.md", "verdict", report["data"]["verdict"])
    return 0


def _s3(args):
    try:
        if args.command == "counterexample":
            cx = timeline.select_counterexample(_find_run(args.run))
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(cx, indent=2, sort_keys=True) + "\n")
            print("counterexample: scenario", cx["scenario_id"], cx["scenario"])
            return 0
        cx = json.loads(args.counterexample.read_text())
        if args.command == "replay":
            if args.repeats < 1 or any(args.out.iterdir() if args.out.exists() else []):
                raise ValueError("--repeats must be >= 1 and --out empty")
            args.out.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ, CHAOSLAB_RESULTS=str(args.out.resolve()))
            s = cx["scenario"]
            rules_file = cx.get("rules_file") or str(rules_module.DEFAULT_TARGET)
            if rules_module.load(rules_file).sha256 != cx.get("rules_sha256"):
                raise ValueError("The rules file changed since this counterexample was recorded")
            subprocess.run(["bash", str(ROOT / "scripts/run_supervised_campaign.sh"), "--target", rules_file, "--repeat",
                            f"{s['fault']}:{s['load']}:{s['jitter_us']}", "--cases", str(args.repeats),
                            "--builds", "both"], env=env, cwd=ROOT, check=False)
            run_dir = _find_run(args.out)
            print("replay:", timeline.replay_count(run_dir, cx))
            return 0
        data = timeline.build_timeline(cx, timeline.replay_count(_find_run(args.replay_run), cx))
        args.out.mkdir(parents=True, exist_ok=True)
        try:
            timeline.render_png(data, args.out / "timeline.png")
        except ModuleNotFoundError as missing:
            if missing.name != "matplotlib":
                raise
            print("timeline.png not written: matplotlib is not installed (timeline.html and timeline.json carry the same data)")
        (args.out / "timeline.html").write_text(timeline.render_html(data))
        (args.out / "timeline.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        print(timeline.caption(data))
        return 0
    except (ValueError, KeyError, OSError, ModuleNotFoundError, suite_verdict.InfraError) as error:  # RulesError is a ValueError
        print("INFRASTRUCTURE ERROR:", error)
        return 3


def main(argv=None):
    parser = argparse.ArgumentParser(prog="chaoslab", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--suite", required=True)
    run.add_argument("--seed", type=int, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--cases", type=int, default=None,
                     help="trials per build (default: the rules file's min_trials)")
    run.add_argument("--build", choices=sorted(ROLE_CHOICES), default="both",
                     help="buggy = the planted-bug build(s) only, fixed = the candidate build(s) only")
    run.add_argument("--target", type=Path, default=rules_module.DEFAULT_TARGET,
                     help="rules file (default: the bundled nav/motor example)")
    cx = sub.add_parser("counterexample", help="pick a failing buggy trial and its fixed twin from a run")
    cx.add_argument("--run", type=Path, required=True)
    cx.add_argument("--out", type=Path, required=True)
    tl = sub.add_parser("timeline", help="render timeline.png/html/json from a counterexample and a replay run")
    tl.add_argument("--counterexample", type=Path, required=True)
    tl.add_argument("--replay-run", type=Path, required=True)
    tl.add_argument("--out", type=Path, required=True)
    rp = sub.add_parser("replay", help="rerun a counterexample scenario on the guest")
    rp.add_argument("--counterexample", type=Path, required=True)
    rp.add_argument("--repeats", type=int, default=10)
    rp.add_argument("--out", type=Path, required=True)
    init = sub.add_parser("init", help="write a starter rules file from explicit answers (the limit has no default)")
    init.add_argument("--name", required=True)
    init.add_argument("--planner-source", required=True, help="the program that is killed or frozen (a .c file next to --out)")
    init.add_argument("--build-source", required=True, help="the program whose safe-state reaction is tested")
    init.add_argument("--build-name", required=True)
    init.add_argument("--safe-file", required=True, help="status file the program changes when it reaches its safe state")
    init.add_argument("--planner-ready", required=True, help="regular expression for the planner's ready line")
    init.add_argument("--build-ready", required=True, help="regular expression for the program's ready line")
    init.add_argument("--limit-ms", type=int, required=True, help="the deadline in milliseconds, chosen by you")
    init.add_argument("--planted-source", help="optional known-bad build, to show the tester can fail")
    init.add_argument("--planted-name")
    init.add_argument("--out", type=Path, required=True)
    live = sub.add_parser("live", help="live view of a campaign directory (follows until it completes)")
    live.add_argument("--run", type=Path, required=True)
    live.add_argument("--interval", type=float, default=1.0)
    live.add_argument("--once", action="store_true", help="print one frame and exit")
    live.add_argument("--web", action="store_true", help="serve the same view read-only on http://127.0.0.1 instead of the terminal")
    live.add_argument("--port", type=int, default=0, help="port for --web (default: any free port)")
    bundle = sub.add_parser("bundle", help="pack a finished --out folder into a tar with a SHA-256 manifest")
    bundle.add_argument("dir", type=Path)
    bundle.add_argument("out", type=Path)
    view = sub.add_parser("view", help="verify a bundle or --out folder, re-derive every row from the raw logs, and show it (host only)")
    view.add_argument("path", type=Path)
    view.add_argument("--text", action="store_true", help="print the summary only; no local page")
    view.add_argument("--svg", type=Path, help="also write the summary as an SVG image")
    view.add_argument("--port", type=int, default=0, help="local page port (127.0.0.1 only; 0 = any free port)")
    report = sub.add_parser("report", help="write report.md and report.json from a campaign directory")
    report.add_argument("--run", type=Path, required=True)
    report.add_argument("--cases", type=int, required=True)
    report.add_argument("--out", type=Path, required=True)
    run.add_argument("--resume", action="store_true",
                     help="continue the interrupted run inside --out (same rules file, seed, cases and guest, or it is refused)")
    run.add_argument("--live", action="store_true", help="show the live view while the guest trials run")
    run.add_argument("--evaluate-only", type=Path, help="evaluate an existing campaign directory")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 3 if stop.code else 0
    if args.command == "bundle":
        import viewer
        try:
            manifest = viewer.write_bundle(args.dir, args.out)
        except (viewer.IntegrityError, OSError) as error:
            print(f"INFRASTRUCTURE ERROR: {error}")
            return 3
        print(f"bundle {args.out}: {len(manifest['files'])} files, sha256 {viewer._sha(args.out)}")
        return 0
    if args.command == "init":
        import rules_init
        try:
            rules_init.write(args.out, name=args.name, planner_source=args.planner_source, build_source=args.build_source,
                             build_name=args.build_name, safe_file=args.safe_file, planner_ready=args.planner_ready,
                             build_ready=args.build_ready, limit_ms=args.limit_ms, planted_source=args.planted_source,
                             planted_name=args.planted_name)
        except rules_init.InitError as error:
            print("INFRASTRUCTURE ERROR:", error)
            return 3
        print(f"wrote {args.out}; read it, edit it, then: ./chaoslab run --suite safety --target {args.out} --seed 1")
        return 0
    if args.command == "view":
        import viewer
        return viewer.view(args.path, text=args.text or bool(args.svg), port=args.port, svg=args.svg)
    if args.command == "report":
        return _report(args)
    if args.command == "live":
        return _live(args)
    if args.command in ("counterexample", "timeline", "replay"):
        return _s3(args)
    try:
        # A rules problem ends the command here, before the guest or the output directory is touched.
        target = (rules_module.for_run(args.evaluate_only)[0] if args.evaluate_only
                  else rules_module.load(args.target))
    except rules_module.RulesError as error:
        print("INFRASTRUCTURE ERROR:", error)
        return 3
    if args.cases is None:
        args.cases = target.campaign["min_trials"]
    builds = tuple(b["name"] for b in target.builds if b["role"] in ROLE_CHOICES[args.build])
    if not args.evaluate_only and not args.resume and args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        # Refused before anything is written, so an earlier or duplicate launch is never mixed with this one.
        print(f"INFRASTRUCTURE ERROR: --out {args.out} is not empty; use a new directory (nothing was changed)")
        return 3
    try:
        if args.suite != "safety" or args.cases < 1:
            raise suite_verdict.InfraError(f"Unknown suite {args.suite!r} or bad --cases")
        args.out.mkdir(parents=True, exist_ok=True)
        if args.evaluate_only:
            run_dir = args.evaluate_only
        else:
            env = dict(os.environ, CHAOSLAB_RESULTS=str(args.out.resolve()))
            command = ["bash", str(ROOT / "scripts/run_supervised_campaign.sh"), "--target",
                       str(args.target), "--seed", str(args.seed), "--cases", str(args.cases), "--builds", args.build]
            if args.resume:
                command += ["--resume-run", str(_find_run(args.out).resolve())]
                for name in ("suite-verdict.json", "report.md", "report.json"):   # the earlier answer is kept, not overwritten
                    old = args.out / name
                    if old.exists():
                        n = 1
                        while (args.out / f"{old.stem}.before-resume-{n}{old.suffix}").exists():
                            n += 1
                        old.rename(args.out / f"{old.stem}.before-resume-{n}{old.suffix}")
            proc = subprocess.Popen(command, env=env, cwd=ROOT)
            if args.live:
                _follow(proc, args.out, target, 1.0)
            try:
                code = proc.wait()
            except KeyboardInterrupt:
                # Ctrl-C reaches this process and the campaign together; let the campaign finish its own clean-up, then stop plainly.
                proc.wait()
                print("interrupted: the rows already written are kept; continue with `chaoslab run --resume` and the same --out folder")
                return 130
            hint = "its own output above says why (the guest, the QMP socket and the SSH key are the usual causes)"
            try:
                run_dir = _find_run(args.out)
            except suite_verdict.InfraError:
                raise suite_verdict.InfraError(
                    f"The campaign process exited with code {code} before writing a ledger; {hint}") from None
            if not (run_dir / "completion.json").is_file():
                raise suite_verdict.InfraError(
                    f"The campaign process exited with code {code} before it finished the run "
                    f"(no completion record); {hint}")
        result = suite_verdict.evaluate_run(run_dir, builds, args.cases)
    except (suite_verdict.InfraError, OSError) as error:
        result = {"verdicts": {}, "counts": {}, "exit_code": 3, "error": str(error), "limits_sha256": None,
                  "rules_sha256": target.sha256}
    result.update(suite=args.suite, seed=args.seed, cases=args.cases, builds=list(builds),
                  seed_changes_scenarios=target.scenarios(max(args.cases, 1), args.seed) !=
                  target.scenarios(max(args.cases, 1), args.seed + 1))
    try:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "suite-verdict.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    except OSError as error:
        print("cannot write verdict:", error, file=sys.stderr)
        return 3
    if not result.get("error"):
        report = evidence_report.build_report(run_dir, args.cases, builds)
        (args.out / "report.md").write_text(report["markdown"])
        (args.out / "report.json").write_text(json.dumps(report["data"], indent=2, sort_keys=True) + "\n")
        if report["data"]["exit_code"] != result["exit_code"]:
            result["exit_code"] = report["data"]["exit_code"]
            (args.out / "suite-verdict.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    for build, verdict in result["verdicts"].items():
        c = result["counts"][build]
        tag = result.get("expectation", {}).get(build)
        print(f"{build:12} {verdict:12}{' (' + tag + ')' if tag else ''} PASS={c['PASS']} FAIL={c['FAIL']} INCONCLUSIVE={c['INCONCLUSIVE']}")
    if result.get("headline"):
        print("headline:", result["headline"])
    if result.get("error"):
        print("INFRASTRUCTURE ERROR:", result["error"])
    if not result["seed_changes_scenarios"]:
        print("note: with this few trials every scenario comes from the fixed grid, so --seed does not change them")
    shown = result.get("limits_sha256") or result.get("rules_sha256") or "n/a"
    print(f"exit code {result['exit_code']}  ({'limits' if result.get('limits_sha256') else 'rules file'} sha256 {shown[:12]}…)")
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
