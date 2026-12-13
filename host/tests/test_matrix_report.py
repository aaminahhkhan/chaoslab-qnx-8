"""host/matrix_report.py (the README's matrix report command): reads a results CSV, refuses empty or mixed-build input, and
writes counts and numbers that match the rows. Report only; it produces no verdict."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

import matrix_report
from matrix import LOADS

COLUMNS = ["build", "scenario_id", "fault", "load", "jitter_us", "R1", "R2", "stop_latency_ms", "max_tick_late_ms",
           "prefault_stops", "preload_stops", "max_prefault_stop_age_ms", "stops_before_arming", "stops_during_arming"]


def write_csv(directory, rows):
    path = Path(directory) / "results.csv"
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def row(i, build="b", r1="PASS", r2="PASS", stop="10.0", tick="1.0", load=None):
    return dict(build=build, scenario_id=i, fault="kill", load=load or next(iter(LOADS)), jitter_us=0, R1=r1, R2=r2,
                stop_latency_ms=stop, max_tick_late_ms=tick, prefault_stops="0", preload_stops="", max_prefault_stop_age_ms="",
                stops_before_arming="", stops_during_arming="")


class MatrixReportTests(unittest.TestCase):
    def test_empty_results_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                matrix_report.read_batch(write_csv(d, []))

    def test_mixed_builds_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                matrix_report.read_batch(write_csv(d, [row(0, "a"), row(1, "b")]))

    def test_report_counts_and_numbers_match_the_rows(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_csv(d, [row(0), row(1, r1="FAIL", stop="75.5"), row(2, r2="FAIL", tick="9.25")])
            (Path(d) / "campaign.json").write_text(json.dumps({"requested_trials": 5}))
            batch = matrix_report.read_batch(path)
            out = Path(d) / "out"
            out.mkdir()
            matrix_report.write_report([batch], out)
            text = (out / "report.md").read_text()
        self.assertIn("Completed trial rows total 3 of 5", text)
        self.assertIn("max 75.500 ms", text)
        self.assertIn("max 9.250 ms", text)
        self.assertIn("First R1 failure at scenario 1", text)
        self.assertIn("First R2 failure at scenario 2", text)

    def test_measurements_ignore_rows_without_a_verdict_or_number(self):
        rows = [row(0), row(1, r1="ERROR", stop=""), row(2, stop="")]
        self.assertEqual(matrix_report.measurements(rows, "R1", "stop_latency_ms"), [(0, 10.0, "PASS")])


if __name__ == "__main__":
    unittest.main()
