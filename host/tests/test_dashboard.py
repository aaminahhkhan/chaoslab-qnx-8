"""scripts/dashboard.py: a static page built only from committed evidence. Counts are re-derived from the raw rows and
must agree with the recorded suite verdict; the rules file hash must match the one the run recorded; a missing file is
an error, never an empty panel. The page loads nothing from the network and gives no verdict of its own."""
import gzip
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import dashboard  # noqa: E402


class Dashboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = dashboard.collect(ROOT / "evidence" / "dashboard_sources.json", ROOT)
        cls.html = dashboard.render(cls.data)

    def test_counts_are_rederived_from_rows_and_match_the_recorded_verdict(self):
        for c in self.data["campaigns"]:
            recorded = json.loads((ROOT / c["dir"] / c["verdict_file"]).read_text())
            for build, b in c["builds"].items():
                self.assertEqual(b["counts"], recorded["counts"][build], (c["title"], build))
                self.assertEqual(b["verdict"], recorded["verdicts"][build])
                self.assertEqual(len(b["points"]) + b["no_time"], sum(b["counts"].values()))

    def test_mismatching_counts_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = json.loads((ROOT / "evidence" / "dashboard_sources.json").read_text())
            c = src["campaigns"][-1]
            v = json.loads((ROOT / c["dir"] / c["verdict"]).read_text())
            build = next(iter(v["counts"]))
            v["counts"][build]["PASS"] += 1
            Path(tmp, "v.json").write_text(json.dumps(v))
            rows = gzip.open(ROOT / c["dir"] / c["results"]).read()
            Path(tmp, "r.jsonl.gz").write_bytes(gzip.compress(rows))
            src["campaigns"] = [{**c, "dir": tmp, "verdict": "v.json", "results": "r.jsonl.gz"}]
            Path(tmp, "s.json").write_text(json.dumps(src))
            with self.assertRaises(ValueError):
                dashboard.collect(Path(tmp, "s.json"), ROOT)

    def test_missing_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = json.loads((ROOT / "evidence" / "dashboard_sources.json").read_text())
            src["campaigns"] = [{**src["campaigns"][0], "results": "nope.jsonl.gz"}]
            Path(tmp, "s.json").write_text(json.dumps(src))
            with self.assertRaises(FileNotFoundError):
                dashboard.collect(Path(tmp, "s.json"), ROOT)

    def test_rules_hash_is_checked(self):
        for c in self.data["campaigns"]:
            self.assertIn(c["rules_hash_ok"], (True, False))
        self.assertTrue(all(c["rules_hash_ok"] for c in self.data["campaigns"]))

    def test_page_is_self_contained_and_says_what_pass_means(self):
        self.assertNotRegex(self.html, r'(src|href)="https?://')
        self.assertNotIn("<script src", self.html)
        self.assertIn("not proof", self.html)
        self.assertIn("not a certified", self.html)
        for c in self.data["campaigns"]:
            self.assertIn(c["title"], self.html)

    def test_one_dot_per_timed_trial(self):
        dots = len(re.findall(r'<circle class="t ', self.html))
        self.assertEqual(dots, sum(len(b["points"]) for c in self.data["campaigns"] for b in c["builds"].values()))

    def test_every_open_item_links_to_a_committed_file(self):
        # a folder link is a 404 on the static site, so each open item must name one file
        for o in self.data["open"]:
            self.assertTrue((ROOT / o["file"]).is_file(), o["file"])

    def test_unknown_argument_is_refused_and_nothing_is_written(self):
        before = (ROOT / "docs" / "dashboard.html").stat().st_mtime_ns
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "dashboard.py"), "--help"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual((ROOT / "docs" / "dashboard.html").stat().st_mtime_ns, before)

    def test_readme_does_not_say_the_page_has_every_campaign(self):
        # the page shows the completed virtual-machine campaigns only: no real-PC runs, no blind target, no cut-short runs
        lines = [l for l in (ROOT / "README.md").read_text().splitlines() if "dashboard" in l]
        self.assertGreaterEqual(len(lines), 2)
        for line in lines:
            for phrase in ("every campaign", "All campaigns", "all campaigns"):
                self.assertNotIn(phrase, line)
            self.assertIn("virtual-machine", line)

    def test_committed_page_is_up_to_date(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "dashboard.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
