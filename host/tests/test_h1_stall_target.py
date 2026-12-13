"""Diagnostic target: the heater with a feeder that logs every slow beat write (beat file still on /tmp, the USB stick on the PC).
The guard, the rules and the limits must be identical to the original; only the feeder gains the logging."""
import hashlib
from pathlib import Path
import unittest

import guest_script
import rules as rl

ROOT = Path(__file__).resolve().parents[2]
H1 = ROOT / "targets" / "h1_heater"
ORIGINAL_HASH = "69673375ecd5f345b95818b546b5941be98056dbe9227f44831d30dfec3dff28"


class StallTargetTests(unittest.TestCase):
    def test_the_original_rules_file_is_unchanged(self):
        self.assertEqual(hashlib.sha256((H1 / "h1_heater.toml").read_bytes()).hexdigest(), ORIGINAL_HASH)

    def test_the_copy_loads_with_a_different_hash_and_the_same_files_on_the_stick(self):
        t = rl.load(H1 / "h1_heater_stall.toml")
        self.assertEqual(t.stale_files, ["/tmp/h1_beat", "/tmp/h1_safe"])
        self.assertNotEqual(hashlib.sha256((H1 / "h1_heater_stall.toml").read_bytes()).hexdigest(), ORIGINAL_HASH)

    def test_the_rules_file_differs_only_in_the_name_and_the_feeder_source(self):
        a = (H1 / "h1_heater_stall.toml").read_text().replace("h1_heater_stall", "h1_heater").replace("feeder_stall.c", "feeder.c")
        self.assertEqual(a, (H1 / "h1_heater.toml").read_text())

    def test_the_guard_is_the_original_guard(self):
        t = rl.load(H1 / "h1_heater_stall.toml")
        self.assertEqual({Path(b["source"]).name for b in t.builds}, {"heater_guard.c"})
        self.assertEqual({Path(a["source"]).name for a in t.artifacts}, {"feeder_stall.c"})

    def test_the_feeder_keeps_the_original_beat_logic_and_only_adds_the_logging(self):
        orig = (H1 / "feeder.c").read_text().splitlines()
        new = (H1 / "feeder_stall.c").read_text().splitlines()
        added = [l for l in new if l not in orig]
        self.assertTrue(all(("STALL" in l or "stdint" in l or "syspage" in l or "before" in l or "took_ms" in l) for l in added), added)
        self.assertEqual([l for l in orig if l not in new], [])      # nothing of the original was removed or changed

    def test_the_stall_logging_has_an_exact_line_format(self):
        self.assertIn('"WRITE_STALL beat=%lu ms=%.3f\\n"', (H1 / "feeder_stall.c").read_text())

    def test_the_trial_script_collects_the_feeder_log(self):
        self.assertIn("feeder.log", guest_script.render(rl.load(H1 / "h1_heater_stall.toml")))


if __name__ == "__main__":
    unittest.main()
