"""Host-only evidence bundle and viewer (plan Q10). `bundle` packs a finished run folder with a SHA-256 manifest; `view` checks the
manifest, then re-derives every ledger row from the raw logs with the same code the run used (suite_verdict.evaluate_run), so the
viewer can never show a verdict the raw logs do not support. Needs no QNX SDK, guest or network (the page binds to 127.0.0.1)."""
import hashlib
import html
import http.server
import json
import tarfile
import tempfile
import threading
from pathlib import Path

import suite_verdict

MANIFEST = "manifest.json"
TOP_FILES = ("suite-verdict.json", "report.md", "report.json")
RUN_FILES = ("results.jsonl", "completion.json", "rules.toml", "predeclared.json", "environment.json")
INTEGRITY = 3


class IntegrityError(Exception):
    pass


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _find_run(out):
    runs = sorted(p for p in Path(out).iterdir() if p.is_dir() and (p / "results.jsonl").is_file())
    if len(runs) != 1:
        raise IntegrityError(f"expected exactly one run folder with a ledger in {out}, found {len(runs)}")
    return runs[0]


def collect(out):
    """Files that go in a bundle, as paths relative to the output folder."""
    out = Path(out)
    run = _find_run(out)
    files = [out / name for name in TOP_FILES]
    files += [run / name for name in RUN_FILES]
    files += sorted(p for p in (run / "trials").rglob("*") if p.is_file())
    missing = [str(p.relative_to(out)) for p in files if not p.is_file()]
    if missing:
        raise IntegrityError("cannot bundle, missing: " + ", ".join(missing))
    return [p.relative_to(out).as_posix() for p in files]


def write_bundle(out, tar_path):
    out = Path(out)
    names = collect(out)
    manifest = {"files": {n: _sha(out / n) for n in names}, "format": 1}
    with tempfile.TemporaryDirectory() as tmp:
        mpath = Path(tmp) / MANIFEST
        mpath.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        with tarfile.open(tar_path, "w") as tar:
            tar.add(mpath, arcname=MANIFEST)
            for n in names:
                tar.add(out / n, arcname=n)
    return manifest


def _extract(tar_path, dest):
    with tarfile.open(tar_path) as tar:
        for member in tar.getmembers():
            target = (Path(dest) / member.name).resolve()
            if not member.isfile() or not str(target).startswith(str(Path(dest).resolve()) + "/"):
                raise IntegrityError(f"unsafe entry in bundle: {member.name}")
        tar.extractall(dest)


def verify_manifest(folder):
    folder = Path(folder)
    try:
        manifest = json.loads((folder / MANIFEST).read_text())["files"]
    except (OSError, ValueError, KeyError) as error:
        raise IntegrityError(f"manifest unreadable: {error}") from error
    actual = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} - {MANIFEST}
    if actual - set(manifest):
        raise IntegrityError("file not in the manifest: " + sorted(actual - set(manifest))[0])
    if set(manifest) - actual:
        raise IntegrityError("file listed in the manifest is missing: " + sorted(set(manifest) - actual)[0])
    for name, digest in manifest.items():
        if _sha(folder / name) != digest:
            raise IntegrityError(f"hash mismatch: {name}")
    return len(manifest)


def check(folder):
    """Manifest, then full re-derivation. Returns (stored, derived); raises IntegrityError on any disagreement."""
    folder = Path(folder)
    files = verify_manifest(folder)
    try:
        stored = json.loads((folder / "suite-verdict.json").read_text())
        builds, cases = stored["builds"], stored["cases"]
    except (OSError, ValueError, KeyError) as error:
        raise IntegrityError(f"suite-verdict.json unusable: {error}") from error
    try:
        derived = suite_verdict.evaluate_run(_find_run(folder), builds, cases)
    except suite_verdict.InfraError as error:
        raise IntegrityError(f"re-derivation failed: {error}") from error
    if derived["verdicts"] != stored.get("verdicts") or derived["exit_code"] != stored.get("exit_code"):
        raise IntegrityError(f"stored verdicts {stored.get('verdicts')} differ from the re-derived {derived['verdicts']}")
    derived["manifest_files"] = files
    return stored, derived


def summary_text(derived):
    lines = [f"target {derived['target']}  adapter level {derived['adapter_level']}  rules {derived['rules_sha256']}"]
    for build, verdict in derived["verdicts"].items():
        c = derived["counts"][build]
        tag = derived.get("expectation", {}).get(build)
        lines.append(f"{build:14} {verdict:13}{' (' + tag + ')' if tag else ''} PASS={c['PASS']} FAIL={c['FAIL']} INCONCLUSIVE={c['INCONCLUSIVE']}")
    lines.append(f"headline: {derived['headline']}")
    led = derived["ledger"]
    lines.append(f"integrity: manifest of {derived['manifest_files']} files verified; {led['rederived_rows']} rows re-derived from raw logs, "
                 f"{led['skipped_error_rows']} errored rows counted not re-derived; results.jsonl sha256 {led['results_sha256']}")
    lines.append("A PASS means no violation was seen in the trials run, not proof. ChaosLab is not a certified tool.")
    return "\n".join(lines)


def render_svg(text, width=150):
    """The summary as a self-contained SVG image (monospace text on a dark panel), for the README. Long lines are wrapped."""
    import textwrap
    lines = []
    for line in text.splitlines():
        lines += textwrap.wrap(line, width, subsequent_indent="  ") or [""]
    height = 28 + 18 * len(lines)
    body = "".join(f'<text x="14" y="{26 + 18 * i}">{html.escape(l)}</text>' for i, l in enumerate(lines))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(width * 8.4 + 28)}" height="{height}" viewBox="0 0 {int(width * 8.4 + 28)} {height}">'
            f'<rect width="100%" height="100%" rx="8" fill="#14181f"/><g font-family="monospace" font-size="13" fill="#d8dee9">{body}</g></svg>\n')


def page(derived):
    body = html.escape(summary_text(derived))
    return ("<!doctype html><meta charset=utf-8><title>ChaosLab evidence</title>"
            "<body style='font:14px monospace;max-width:110ch;margin:2em auto'><h1>ChaosLab evidence view</h1>"
            f"<pre>{body}</pre></body>").encode()


def serve(derived, port=0, once=False):
    content = page(derived)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", port), Handler)
    print(f"serving http://127.0.0.1:{server.server_address[1]}/ (Ctrl-C to stop)", flush=True)
    if once:
        threading.Thread(target=server.handle_request).start()
        return server
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return server


def view(path, text=True, port=0, svg=None):
    """Returns 0 when the saved evidence verified (the run's own verdict code is printed, never changed or turned into an exit status) and 3 on any integrity problem."""
    path = Path(path)
    tmp = None
    try:
        folder = path
        if path.is_file():
            tmp = tempfile.TemporaryDirectory()
            _extract(path, tmp.name)
            folder = Path(tmp.name)
        _, derived = check(folder)
    except (IntegrityError, OSError, tarfile.TarError) as error:
        print(f"INTEGRITY ERROR: {error}")
        return INTEGRITY
    finally:
        if tmp and text:
            tmp.cleanup()
    print(summary_text(derived))
    print(f"run verdict code {derived['exit_code']} (0 PASS, 1 FAIL, 2 INCONCLUSIVE); this command exits 0 because the evidence verified")
    if svg:
        Path(svg).write_text(render_svg(summary_text(derived)))
    if not text:
        serve(derived, port)
        if tmp:
            tmp.cleanup()
    return 0
