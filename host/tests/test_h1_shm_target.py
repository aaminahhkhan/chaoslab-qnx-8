"""Diagnostic target: the heater with its beat and safe files in memory (/dev/shmem) instead of /tmp (the USB stick on the real PC).
Only paths differ from the original; the original rules file stays byte-identical; the pipeline script moves the files out of /dev/shmem between trials."""
import hashlib
from pathlib import Path
import re
import tempfile
import unittest

import guest_script
import rules as rl

ROOT = Path(__file__).resolve().parents[2]
H1 = ROOT / "targets" / "h1_heater"
ORIGINAL_HASH = "69673375ecd5f345b95818b546b5941be98056dbe9227f44831d30dfec3dff28"


def paths_normalised(text):
    return text.replace("/dev/shmem/", "/tmp/")


class ShmTargetTests(unittest.TestCase):
    def test_the_original_rules_file_is_unchanged(self):
        self.assertEqual(hashlib.sha256((H1 / "h1_heater.toml").read_bytes()).hexdigest(), ORIGINAL_HASH)

    def test_the_copy_loads_and_has_a_different_hash(self):
        t = rl.load(H1 / "h1_heater_shm.toml")
        self.assertEqual(t.stale_files, ["/dev/shmem/h1_beat", "/dev/shmem/h1_safe"])
        self.assertNotEqual(hashlib.sha256((H1 / "h1_heater_shm.toml").read_bytes()).hexdigest(), ORIGINAL_HASH)

    def test_the_rules_loader_still_refuses_other_places(self):
        for bad in ('"/etc/h1_beat"', '"/dev/shmem/sub/h1_beat"', '"/dev/h1_beat"', '"/dev/shmem/"', '"/dev/shmem/../etc"'):
            with self.subTest(path=bad), tempfile.TemporaryDirectory() as d:
                text = (H1 / "h1_heater_shm.toml").read_text().replace('"/dev/shmem/h1_beat"', bad)
                for name in ("feeder_shm.c", "heater_guard_shm.c"):
                    (Path(d) / name).write_text((H1 / name).read_text())
                (Path(d) / "x.toml").write_text(text)
                with self.assertRaises(rl.RulesError):
                    rl.load(Path(d) / "x.toml")

    def test_the_copy_differs_from_the_original_only_in_names_and_paths(self):
        self.assertEqual(paths_normalised((H1 / "feeder_shm.c").read_text()), (H1 / "feeder.c").read_text())
        self.assertEqual(paths_normalised((H1 / "heater_guard_shm.c").read_text()), (H1 / "heater_guard.c").read_text())
        a = paths_normalised((H1 / "h1_heater_shm.toml").read_text()).replace("_shm", "")
        self.assertEqual(a, (H1 / "h1_heater.toml").read_text())

    def test_no_file_path_in_the_copied_sources_is_left_in_tmp(self):
        for name in ("feeder_shm.c", "heater_guard_shm.c"):
            self.assertNotIn('"/tmp/', (H1 / name).read_text(), name)

    def test_the_generated_trial_script_moves_both_files_out_of_shmem_into_the_trial_dir(self):
        script = guest_script.render(rl.load(H1 / "h1_heater_shm.toml"))
        self.assertIn('if [ -e "/dev/shmem/h1_beat" ]; then mv "/dev/shmem/h1_beat" "previous-h1_beat"; fi', script)
        self.assertIn('if [ -e "/dev/shmem/h1_safe" ]; then mv "/dev/shmem/h1_safe" "previous-h1_safe"; fi', script)

    def test_the_original_script_is_unchanged_in_shape(self):
        script = guest_script.render(rl.load(H1 / "h1_heater.toml"))
        self.assertIn('mv "/tmp/h1_beat" "previous-h1_beat"', script)
        self.assertNotIn("/dev/shmem", script)


if __name__ == "__main__":
    unittest.main()
