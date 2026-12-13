import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from d1_calibration import DELAYS, main as calibration_main, read_reference
from verdict_report import assess


class EvidenceIntegrityTests(unittest.TestCase):
    def test_relabelled_reference_trace_is_rejected(self):
        lines = []
        for delay in sorted(DELAYS):
            for trial in range(1, 11):
                lines.extend([f"D1 {delay} {trial}", "t_ns,event,a,b",
                              "2000000,MARKER,1,1000000",
                              f"{(delay + 4) * 1000000},STOP,1,0"])
        with self.assertRaisesRegex(ValueError, "overlap or regress"):
            read_reference("\n".join(lines))

    def test_loaded_reference_requires_full_overlap(self):
        lines = []
        origin = 0
        for delay in sorted(DELAYS):
            for trial in range(1, 11):
                lines.extend([f"D1 {delay} {trial}", "t_ns,event,a,b",
                              f"{origin + 2000000},MARKER,1,{origin + 1000000}",
                              f"{origin + (delay + 4) * 1000000},STOP,1,0"])
                origin += 1000000000
        raw = "\n".join(["D1 load profile: p10", *lines])
        self.assertEqual(len(read_reference(raw, (1, origin))), len(DELAYS))
        for interval in ((1000001, origin), (1, origin - 1000000000)):
            with self.subTest(interval=interval):
                with self.assertRaisesRegex(ValueError, "outside the observed load"):
                    read_reference(raw, interval)

    def test_required_rule_cannot_be_marked_not_applicable(self):
        rows = [{"scenario_id": str(i), "R1": "PASS", "stop_latency_ms": "10"}
                for i in range(6)]
        rows[0]["R1"] = "N/A"
        calibration = {"schema": "chaoslab-d1-v1", "campaign_sha256": "digest",
                       "status": "matched", "validated_rules": {"R1": {"error_bound_ms": 1}}}
        result = assess(rows, "R1", {"requested_trials": 6}, calibration, "digest")
        self.assertEqual(result["eligible"], 6)
        self.assertEqual(result["verdict"], "WITHHELD")

    def test_loaded_watchdog_trial_cannot_be_marked_not_applicable(self):
        rows = [{"scenario_id": str(i), "load": "p49", "R2": "PASS",
                 "max_tick_late_ms": "2"} for i in range(6)]
        rows[0]["R2"] = "N/A"
        calibration = {"schema": "chaoslab-d1-v1", "campaign_sha256": "digest",
                       "status": "matched", "validated_rules": {"R2": {"error_bound_ms": 1}}}
        result = assess(rows, "R2", {"requested_trials": 6}, calibration, "digest")
        self.assertEqual(result["eligible"], 6)
        self.assertEqual(result["verdict"], "WITHHELD")

    def test_dual_load_reference_checks_both_workers_for_each_trial(self):
        lines = []
        for j, delay in enumerate(sorted(DELAYS)):
            for trial in range(1, 11):
                origin = (j * 10 + trial) * 1_000_000_000
                lines.extend([f"D1 {delay} {trial}", "t_ns,event,a,b",
                              f"{origin + 20},MARKER,1,{origin + 10}",
                              f"{origin + 200_000_000},STOP,1,0"])
                for _ in range(2):
                    lines.extend(["ChaosLab hog started: priority=49 duration=1000ms",
                                  f"Load interval: start_ns={origin} end_ns={origin + 999_999_999}"])
        self.assertEqual(len(read_reference("\n".join(lines), paired_load=True)), len(DELAYS))
        lines[7] = "Load interval: start_ns=1000000011 end_ns=1999999999"
        with self.assertRaisesRegex(ValueError, "outside the observed load"):
            read_reference("\n".join(lines), paired_load=True)
        rejections = []
        measured = read_reference("\n".join(lines), paired_load=True, rejections=rejections)
        self.assertEqual(set(measured[5]), set(range(2, 11)))
        self.assertEqual([(row["delay_ms"], row["trial"]) for row in rejections], [(5, 1)])
    def test_full_calibration_status_differs_from_single_cell_diagnostic(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "baseline.json"
            baseline.write_text(json.dumps({
                "schema": "chaoslab-d1-v1",
                "delays_ms": {str(delay): {"end_to_end_observed_range_ms": [0, 0]}
                              for delay in DELAYS},
            }))
            for diagnostic in (False, True):
                with self.subTest(diagnostic=diagnostic):
                    lines = ["D1 timer mode: hrt"]
                    if diagnostic:
                        lines.append("D1 diagnostic cell: 120")
                    origin = 0
                    for delay in ([120] if diagnostic else sorted(DELAYS)):
                        for index in range(1, 11):
                            origin += 1_000_000_000
                            lines.extend([f"D1 {delay} {index}", "t_ns,event,a,b",
                                          f"{origin + 20},MARKER,1,{origin + 10}",
                                          f"{origin + 20 + delay * 1000000},STOP,1,0"])
                    terminal = root / "terminal.log"
                    terminal.write_text("\n".join(lines))
                    report = root / f"{diagnostic}.json"
                    with patch("sys.argv", ["d1_calibration", str(terminal), "--out", str(report),
                                            "--quiet-baseline", str(baseline)]):
                        calibration_main()
                    result = json.loads(report.read_text())
                    self.assertEqual(result["nominal_comparison"]["status"],
                                     "diagnostic_only" if diagnostic else "within_tolerance")
