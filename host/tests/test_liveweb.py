"""S4b: a read-only live page on localhost that shows the same snapshot as `chaoslab live`. It never writes, never serves another
file, and only listens on the loopback address."""
import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path

import liveweb
from test_liveview import TARGET, row, run_dir


def start(run):
    server = liveweb.make_server(run, TARGET, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def get(url, method="GET", data=None):
    request = urllib.request.Request(url, method=method, data=data)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.headers.get("Content-Type", ""), response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type", ""), error.read().decode()


class WebTests(unittest.TestCase):
    def setUp(self):
        self.run = run_dir([row(0, "motor_buggy", "FAIL", lat=94.59), row(1, "motor_fixed")])
        self.server, self.base = start(self.run)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_it_listens_only_on_the_loopback_address(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_the_page_shows_the_same_frame_as_the_terminal_view(self):
        status, kind, body = get(self.base + "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", kind)
        self.assertIn("margin -44.59", body)
        self.assertIn('http-equiv="refresh"', body)

    def test_the_snapshot_endpoint_is_json_with_the_counts(self):
        status, kind, body = get(self.base + "/snapshot.json")
        self.assertEqual(status, 200)
        self.assertIn("application/json", kind)
        data = json.loads(body)
        self.assertEqual(data["target"], TARGET.name)
        self.assertIn("builds", data)

    def test_the_page_follows_the_ledger_as_it_grows(self):
        before = json.loads(get(self.base + "/snapshot.json")[2])
        with open(self.run / "results.jsonl", "a") as ledger:
            ledger.write(json.dumps(row(2, "motor_fixed")) + "\n")
        after = json.loads(get(self.base + "/snapshot.json")[2])
        self.assertNotEqual(before, after)

    def test_nothing_can_be_written_and_no_other_path_is_served(self):
        for method in ("POST", "PUT", "DELETE"):
            self.assertEqual(get(self.base + "/", method=method, data=b"x" if method != "DELETE" else None)[0], 405, method)
        for path in ("/etc/passwd", "/../README.md", "/results.jsonl", "/predeclared.json", "/%2e%2e/README.md"):
            self.assertEqual(get(self.base + path)[0], 404, path)

    def test_a_broken_run_folder_is_reported_not_crashed_on(self):
        for p in self.run.iterdir():
            p.unlink()
        status, _, body = get(self.base + "/snapshot.json")
        self.assertEqual(status, 503)
        self.assertIn("no run", body.lower())


class DocsTests(unittest.TestCase):
    def test_the_readme_names_the_web_flag(self):
        self.assertIn("live --run results/runs/mine --web", (Path(__file__).resolve().parents[2] / "README.md").read_text())


class CliTests(unittest.TestCase):
    def test_the_web_flag_exists_and_refuses_a_missing_run(self):
        import chaoslab_cli
        self.assertEqual(chaoslab_cli.main(["live", "--run", "/no/such/run", "--web"]), 3)


if __name__ == "__main__":
    unittest.main()
