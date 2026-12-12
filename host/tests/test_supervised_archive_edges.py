import unittest
from pathlib import Path

import guest_storage
from supervised_evidence import stop_bounds


class AcquisitionEdges(unittest.TestCase):
    def test_earlier_stop_cannot_replace_later_fault_response(self):
        terminal = ("motor_pid=7\nSUPERVISOR_READY pid=8 chid=1\n"
                    "motor dual clock: cycles_per_sec=1000000000\n"
                    "FAULT_CLOCK hz=1000000000 before=100,101,102 after=104,105,106\n"
                    "ACTUATOR owner=8 count=1 cause=2 hz=1000000000 before=300 cycles=301 after=302 observed=303\n")
        trace = ("t_ns,event,a,b\n52,STOP,1,20\n52,STOP_CYCLES,0,51\n52,STOP_MONO_BEFORE,0,50\n"
                 "202,STOP,1,100\n202,STOP_CYCLES,0,201\n202,STOP_MONO_BEFORE,0,200\n")
        result = stop_bounds(trace, terminal)
        self.assertEqual([r["mono_ns"] for r in result["motor"]], [[94, 102]])
        self.assertEqual([r["mono_ns"] for r in result["prefault_motor"]], [[-56, -48]])
        with self.assertRaises(ValueError):
            stop_bounds(trace.split("202,STOP,1")[0], terminal)

    def test_only_generated_deployment_names_can_be_reclaimed(self):
        for name in ("supervised_d7_2y1epuwy", "supervised_smoke_fwbzjbnm", "p7_supervised_ab1_x2yz"):
            self.assertEqual(guest_storage.deployment_path(Path("/runs") / name), "/tmp/" + name)
        for name in ("source", "supervised_d7_x", "supervised_d7_abcdefgh;id"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                guest_storage.deployment_path(Path("/runs") / name)
