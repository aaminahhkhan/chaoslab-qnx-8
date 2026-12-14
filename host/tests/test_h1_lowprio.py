"""Runaway-load experiment: the heater guard runs BELOW the CPU load, so the load can preempt it.
The usual heater files keep the guard (58) above every load (at most 49), which cannot show a runaway task above the
safety code. These tests pin the variant: its source is the original with only the priority line changed, its rules file
loads through the strict loader, and every nonzero load that is meant to preempt the guard really has a higher priority."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
H1 = ROOT / "targets" / "h1_heater"
sys.path.insert(0, str(ROOT / "host"))
import rules  # noqa: E402

GUARD_PRIORITY = 30
FEEDER_PRIORITY = 52   # feeder.c and the injector (55) stay above every load, so the fault is still delivered


class LowPriorityGuardSource(unittest.TestCase):
    def test_source_is_the_original_with_only_the_priority_changed(self):
        orig = (H1 / "heater_guard.c").read_text().splitlines()
        low = (H1 / "heater_guard_lowprio.c").read_text().splitlines()
        strip = lambda lines: [l for l in lines if not l.lstrip().startswith(("/*", "*", " *"))]
        a, b = strip(orig), strip(low)
        self.assertEqual(len(a), len(b))
        diffs = [(x, y) for x, y in zip(a, b) if x != y]
        self.assertEqual(len(diffs), 1, diffs)
        self.assertIn(".sched_priority = 58", diffs[0][0])
        self.assertIn(f".sched_priority = {GUARD_PRIORITY}", diffs[0][1])

    def test_original_guard_is_unchanged(self):
        self.assertIn(".sched_priority = 58", (H1 / "heater_guard.c").read_text())


class LowPriorityRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.target = rules.load(H1 / "h1_heater_lowprio.toml")

    def test_builds_use_the_low_priority_guard_and_the_same_polls(self):
        builds = {b["name"]: b for b in self.target.builds}
        self.assertEqual(set(builds), {"guard_slow", "guard_fast"})
        for b in builds.values():
            self.assertEqual(Path(b["source"]).name, "heater_guard_lowprio.c")
        self.assertEqual(builds["guard_slow"]["flags"], ["-DPOLL_MS=40"])
        self.assertEqual(builds["guard_fast"]["flags"], ["-DPOLL_MS=5"])
        self.assertEqual(builds["guard_slow"]["role"], "planted_bug")
        self.assertEqual(builds["guard_fast"]["role"], "candidate")

    def test_tier_profile_names_the_real_priorities(self):
        profile = self.target.tier_profile
        self.assertIn(f"guard {GUARD_PRIORITY}", profile)
        self.assertIn(f"feeder {FEEDER_PRIORITY}", profile)

    def test_the_load_set_has_a_control_and_loads_above_the_guard(self):
        loads = {l["id"]: l for l in self.target.loads}
        self.assertEqual(loads["none"]["copies"], 0)
        below = [l for l in loads.values() if l["copies"] and l["priority"] < GUARD_PRIORITY]
        above = [l for l in loads.values() if l["copies"] and l["priority"] > GUARD_PRIORITY]
        self.assertTrue(below, "needs a control load below the guard")
        self.assertTrue(any(l["copies"] >= 2 for l in above), "needs two copies above the guard to fill both vCPUs")
        for l in above:
            self.assertLess(l["priority"], FEEDER_PRIORITY)
            self.assertNotIn("extreme", l)

    def test_rules_and_limits_are_the_same_as_the_ordinary_heater(self):
        ordinary = rules.load(H1 / "h1_heater.toml")
        key = lambda t: [(r["id"], r["kind"], r.get("limit_ms")) for r in t.rules]
        self.assertEqual(key(self.target), key(ordinary))
        self.assertEqual(self.target.faults, ordinary.faults)


if __name__ == "__main__":
    unittest.main()
