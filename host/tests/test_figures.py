"""README figures: built only from the saved ledgers by host/figures.py with no plotting library, with the numbers they show written
next to them in docs/figures/figure_data.json. Nothing in a figure is typed in by hand."""
import gzip
import json
import re
import tempfile
import unittest
from pathlib import Path

import figures

ROOT = Path(__file__).resolve().parents[2]


def ledger(rows):
    d = Path(tempfile.mkdtemp())
    p = d / "results.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return p


def row(build, **kw):
    base = dict(build=build, stop="PASS", no_false_trip="PASS")
    base.update(kw)
    return base


class CountTests(unittest.TestCase):
    def test_a_trial_counts_as_failed_when_any_rule_failed_and_errors_are_counted_not_dropped(self):
        p = ledger([row("fast"), row("fast", stop="FAIL", stop_latency_ms=70.0), row("fast", stop="INCONCLUSIVE", no_false_trip="FAIL"),
                    row("fast", stop="INCONCLUSIVE", no_false_trip="INCONCLUSIVE"), row("slow", stop="FAIL", stop_latency_ms=95.0)])
        c = figures.counts(p)
        self.assertEqual(c["fast"], dict(n=4, failed=2, inconclusive=2))
        self.assertEqual(c["slow"], dict(n=1, failed=1, inconclusive=0))

    def test_rows_with_an_unknown_verdict_value_count_as_inconclusive_not_pass(self):
        p = ledger([row("fast", stop="WEIRD")])
        self.assertEqual(figures.counts(p)["fast"]["inconclusive"], 1)

    def test_a_gzip_ledger_reads_the_same_as_a_plain_one(self):
        rows = [row("fast"), row("fast", stop="FAIL")]
        p = ledger(rows)
        gz = p.with_suffix(".jsonl.gz")
        gz.write_bytes(gzip.compress(p.read_bytes()))
        self.assertEqual(figures.counts(gz), figures.counts(p))

    def test_a_broken_ledger_line_is_an_error_not_a_silent_skip(self):
        p = ledger([row("fast")])
        p.write_text(p.read_text() + "{not json\n")
        with self.assertRaises(figures.FigureError):
            figures.counts(p)


class SvgTests(unittest.TestCase):
    def test_the_figures_are_valid_xml_and_show_the_sample_size_of_every_run(self):
        import xml.dom.minidom
        data = figures.build_data(ROOT)
        for name, svg in figures.render_all(data).items():
            xml.dom.minidom.parseString(svg)
            self.assertNotIn("http://", svg.replace("http://www.w3.org/2000/svg", ""), name)
        text = figures.render_all(data)["failures_by_run.svg"]
        for run in data["runs"]:
            self.assertIn(f"{run['fixed']['failed']} of {run['fixed']['n']}", text, run["label"])

    def test_failures_and_the_environment_are_named_in_the_figure_not_only_the_wins(self):
        data = figures.build_data(ROOT)
        text = figures.render_all(data)["failures_by_run.svg"]
        self.assertIn("VM", text)
        self.assertIn("real PC", text)
        self.assertIn("5 of 400", text)

    def test_the_latency_figure_marks_the_declared_limit_and_uses_the_recorded_values(self):
        data = figures.build_data(ROOT)
        svg = figures.render_all(data)["stop_latency.svg"]
        self.assertIn("50 ms limit", svg)
        self.assertIn("1428", json.dumps(data["latencies"]))

    def test_the_flow_figure_has_the_four_stages(self):
        svg = figures.render_all(figures.build_data(ROOT))["how_it_works.svg"]
        for word in ("rules file", "QNX run", "raw logs", "verdict"):
            self.assertIn(word, svg)


class CommittedFilesTests(unittest.TestCase):
    def test_the_committed_data_and_figures_are_up_to_date(self):
        data = figures.build_data(ROOT)
        self.assertEqual(json.loads((ROOT / "docs" / "figures" / "figure_data.json").read_text()), json.loads(json.dumps(data)))
        for name, svg in figures.render_all(data).items():
            self.assertEqual((ROOT / "docs" / "figures" / name).read_text(), svg, name)

    def test_the_readme_embeds_every_figure_with_a_caption_that_names_the_environment(self):
        text = (ROOT / "README.md").read_text()
        for name in ("failures_by_run.svg", "stop_latency.svg", "how_it_works.svg"):
            self.assertIn(f"docs/figures/{name}", text)
        self.assertRegex(text, r"(?i)virtual machine[^\n]*real PC|real PC[^\n]*virtual machine")

    def test_every_run_in_the_figure_data_names_an_existing_ledger(self):
        for run in json.loads((ROOT / "docs" / "figures" / "figure_data.json").read_text())["runs"]:
            self.assertTrue((ROOT / run["ledger"]).is_file(), run["ledger"])


if __name__ == "__main__":
    unittest.main()
