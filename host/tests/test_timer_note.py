"""The timer-pulse note (evidence/h2_deps/timer_pulse_priority.txt) says which programs set the pulse priority explicitly
and which rules files still use the inherit-flag heater guard. Both lists are parsed from two fixed lines and must equal
what the sources on disk do: a blanket claim that every h2_deps target is explicit was false for five rules files."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
H2 = ROOT / "targets" / "h2_deps"
NOTE = ROOT / "evidence" / "h2_deps" / "timer_pulse_priority.txt"
HEATER_GUARD = ROOT / "targets" / "h1_heater" / "heater_guard.c"
sys.path.insert(0, str(ROOT / "host"))
import rules  # noqa: E402

EXPLICIT = "  explicit pulse priority (h2_periodic in h2_common.h):"
INHERIT = "  inherit flag (unchanged targets/h1_heater/heater_guard.c):"


def listed(prefix):
    lines = [l for l in NOTE.read_text().splitlines() if l.startswith(prefix)]
    if len(lines) != 1:
        raise AssertionError(f"expected exactly one line starting {prefix.strip()!r}, found {len(lines)}")
    names = lines[0][len(prefix):].split()
    if len(names) != len(set(names)):
        raise AssertionError(f"duplicate names in {prefix.strip()!r}")
    return set(names)


def calls_h2_periodic(path):
    return re.search(r"=\s*h2_periodic\(", path.read_text()) is not None


class TimerNote(unittest.TestCase):
    def test_explicit_list_is_exactly_the_programs_that_use_h2_periodic(self):
        actual = {p.name for p in H2.glob("*.c") if calls_h2_periodic(p)}
        self.assertTrue(actual)
        self.assertEqual(listed(EXPLICIT), actual)
        for name in actual:
            self.assertNotIn("SIGEV_PULSE_PRIO_INHERIT", (H2 / name).read_text(), name)
        self.assertNotIn("SIGEV_PULSE_PRIO_INHERIT", (H2 / "h2_common.h").read_text())

    def test_inherit_list_is_exactly_the_rules_files_that_build_the_heater_guard(self):
        actual = set()
        for toml in H2.glob("*.toml"):
            t = rules.load(toml)
            if any(Path(i["source"]).resolve() == HEATER_GUARD.resolve() for i in t.artifacts + t.builds):
                actual.add(toml.name)
        self.assertTrue(actual)
        self.assertEqual(listed(INHERIT), actual)
        self.assertIn("SIGEV_PULSE_PRIO_INHERIT", HEATER_GUARD.read_text())

    def test_no_blanket_claim_that_every_target_is_explicit(self):
        flat = " ".join(NOTE.read_text().split())
        self.assertNotIn("dependency-fault targets (targets/h2_deps) set the pulse priority explicitly", flat)


if __name__ == "__main__":
    unittest.main()
