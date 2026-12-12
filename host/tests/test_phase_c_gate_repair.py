import unittest

from supervised_evidence import stop_bounds


class SupervisedStops(unittest.TestCase):
    def setUp(self):
        self.terminal = (
            "FAULT_CLOCK hz=1000000000 before=100,101,102 after=105,106,107\n"
            "motor dual clock: cycles_per_sec=1000000000\n"
            "motor_pid=77\nSUPERVISOR_READY pid=42 chid=1\n"
            "ACTUATOR owner=42 count=1 cause=2 hz=1000000000 before=800 cycles=801 after=802 observed=804\n"
        )
        self.csv = ("t_ns,event,a,b\n500,STOP,1,400\n"
                    "500,STOP_CYCLES,0,499\n500,STOP_MONO_BEFORE,0,498\n")

    def test_both_stop_endpoints(self):
        evidence = stop_bounds(self.csv, self.terminal)
        self.assertEqual(evidence["motor"][0]["mono_ns"], [391, 400])
        self.assertEqual(evidence["actuator"]["mono_ns"], [693, 702])
        self.assertEqual(evidence["actuator_observation_upper_ns"], 704)

    def test_missing_duplicate_or_wrong_clock_must_be_rejected(self):
        for bad in (self.csv.replace("STOP_CYCLES", "OTHER"),
                    self.csv + "500,STOP_CYCLES,0,499\n",
                    self.csv + "600,STOP,1,500\n",
                    self.csv + "600,STOP_CYCLES,0,599\n",
                    self.csv.replace(",499", ",10000000")):
            with self.subTest(csv=bad), self.assertRaises(ValueError):
                stop_bounds(bad, self.terminal)

    def test_wrong_owner_or_incomplete_actuator_stop(self):
        for bad in (self.terminal.replace("owner=42","owner=77"),
                    self.terminal.replace("count=1","count=2"),
                    self.terminal.replace("cycles=801","cycles=0")):
            with self.subTest(terminal=bad), self.assertRaises(ValueError):
                stop_bounds(self.csv, bad)
