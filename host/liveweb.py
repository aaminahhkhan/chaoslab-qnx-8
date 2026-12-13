"""Read-only live page for a campaign folder (the same snapshot and frame as `chaoslab live`), served on 127.0.0.1 only.
GET / returns the frame as HTML that reloads itself; GET /snapshot.json returns the snapshot. Every other path is 404 and every
other method is 405, so nothing in the run folder can be read through it or changed."""
import html
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import liveview


def make_server(run_dir, target, port=0):
    run = Path(run_dir)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, kind, body):
            data = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path not in ("/", "/snapshot.json"):
                return self._send(404, "text/plain; charset=utf-8", "not found\n")
            if not ((run / "predeclared.json").is_file() or (run / "results.jsonl").is_file()):
                return self._send(503, "text/plain; charset=utf-8", "no run found in the folder yet\n")
            try:
                snap = liveview.snapshot(run, target)
                if self.path == "/snapshot.json":
                    return self._send(200, "application/json", json.dumps(snap, sort_keys=True) + "\n")
                frame = html.escape(liveview.render(snap, target, color=False))
            except (OSError, ValueError) as error:
                return self._send(503, "text/plain; charset=utf-8", f"cannot read the run: {error}\n")
            self._send(200, "text/html; charset=utf-8",
                       '<!doctype html><meta charset=utf-8><meta http-equiv="refresh" content="2"><title>ChaosLab live</title>'
                       f"<body style='font:14px monospace;margin:1em'><pre>{frame}</pre></body>")

        def _refuse(self):
            self._send(405, "text/plain; charset=utf-8", "read-only\n")

        do_POST = do_PUT = do_DELETE = do_PATCH = _refuse

        def log_message(self, *args):
            pass

    return HTTPServer(("127.0.0.1", port), Handler)
