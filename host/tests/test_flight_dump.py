import unittest

from flight_dump import capture


class FlightDumpTests(unittest.TestCase):
    def test_retains_full_window_and_ends_recent_at_selected_stop(self):
        rows = [{"t_ns": i * 200_000_000, "event": "STOP" if i in (60, 65) else "CMD_RX",
                 "a": 0, "b": 0} for i in range(70)]
        result = capture(rows, occurrence=1)
        self.assertEqual(result["trigger_ns"], 12_000_000_000)
        self.assertEqual(len(result["events"]), 51)
        self.assertEqual(len(result["recent"]), 50)
        self.assertEqual(result["recent"][-1]["event"], "STOP")
        self.assertTrue(result["covers_requested_window"])

    def test_reports_partial_window_and_requires_trigger(self):
        rows = [{"t_ns": 10, "event": "STOP", "a": 0, "b": 0}]
        self.assertFalse(capture(rows)["covers_requested_window"])
        self.assertRaises(ValueError, capture, [])
