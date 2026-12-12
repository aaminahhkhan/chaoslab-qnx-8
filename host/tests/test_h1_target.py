"""H1: the second target is an ordinary rules file plus plain programs; ChaosLab code does not change for it."""
import re
import subprocess
import unittest
from pathlib import Path

import guest_script
import rules as rl

ROOT = Path(__file__).resolve().parents[2]
H1 = ROOT / "targets" / "h1_heater"


class H1ShapeTests(unittest.TestCase):
    def test_all_three_rules_files_load_with_their_adapter_levels(self):
        levels = {name: rl.load(H1 / f"{name}.toml").adapter_level
                  for name in ("h1_heater", "h1_heater_noprobe", "h1_heater_blackbox")}
        self.assertEqual(levels, {"h1_heater": 1, "h1_heater_noprobe": 1, "h1_heater_blackbox": 0})

    def test_roles_and_rule_come_from_the_file(self):
        t = rl.load(H1 / "h1_heater.toml")
        self.assertEqual(t.roles, {"guard_slow": "planted_bug", "guard_fast": "candidate"})
        self.assertEqual(t.detected_by("guard_slow"), "stop")
        self.assertFalse(t.frozen_limits)

    def test_the_two_builds_differ_only_in_the_reaction_speed_flag(self):
        t = rl.load(H1 / "h1_heater.toml")
        slow, fast = t.builds
        self.assertEqual(slow["source"], fast["source"])
        self.assertEqual((slow["flags"], fast["flags"]), (["-DPOLL_MS=40"], ["-DPOLL_MS=5"]))

    def test_probe_deleted_copy_differs_only_by_the_flag_and_the_name(self):
        main = (H1 / "h1_heater.toml").read_text()
        copy = (H1 / "h1_heater_noprobe.toml").read_text()
        norm = lambda s: re.sub(r"^#.*$", "", s.replace(', "-DNO_PROBE"', "").replace("h1_heater_noprobe", "h1_heater"), flags=re.M)
        self.assertEqual(norm(main).split(), norm(copy).split())
        self.assertEqual(copy.count('"-DNO_PROBE"'), 2)

    def test_generated_scripts_are_valid_shell(self):
        for name in ("h1_heater", "h1_heater_noprobe", "h1_heater_blackbox"):
            script = guest_script.render(rl.load(H1 / f"{name}.toml"))
            subprocess.run(["sh", "-n"], input=script.encode(), check=True)
        self.assertIn('chaoslab_watch" file_change /tmp/h1_safe 500 4000',
                      guest_script.render(rl.load(H1 / "h1_heater_blackbox.toml")))

    def test_programs_use_no_chaoslab_protocol(self):
        for source in H1.glob("*.c"):
            text = source.read_text()
            self.assertNotIn("chaos_proto", text, source.name)
            self.assertNotIn("name_open", text, source.name)
            includes = re.findall(r'#include "([^"]+)"', text)
            self.assertLessEqual(set(includes), {"chaoslab_probe.h"}, source.name)

    def test_probe_header_is_self_contained(self):
        text = (ROOT / "target" / "chaoslab_probe.h").read_text()
        self.assertEqual(re.findall(r'#include "([^"]+)"', text), [])


if __name__ == "__main__":
    unittest.main()
