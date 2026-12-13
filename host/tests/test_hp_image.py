"""The HP USB image must never be able to open the PC's own hard disk: no SATA/IDE/NVMe block driver may start or even be shipped in it.
Checks the recipe files in hardware/hp800g1/ (the QEMU-only test variant is a separate file and is the one place devb-eide may appear)."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECIPE = ROOT / "hardware" / "hp800g1"
FORBIDDEN = re.compile(r"devb-(eide|ahci|nvme|sata|cnd)|devb-ide")
USB_FILES = ("misc/devb-usb-hp.sh", "snippets/ifs_files.type_hp800g1", "snippets/definitions.type_hp800g1",
             "snippets/system_files.type_hp800g1", "snippets/ifs_start.50.type_hp800g1")


def problems(recipe):
    found = []
    for name in USB_FILES:
        path = Path(recipe) / name
        if not path.is_file():
            found.append(f"missing {name}")
            continue
        for number, line in enumerate(path.read_text().splitlines(), 1):
            code = line.split("#", 1)[0] if not line.lstrip().startswith("#define") else line
            if FORBIDDEN.search(code):
                found.append(f"{name}:{number} starts or ships an internal-disk driver: {line.strip()}")
    return found


class HpImageRecipeTests(unittest.TestCase):
    def test_the_usb_recipe_has_no_internal_disk_driver(self):
        self.assertEqual(problems(RECIPE), [])

    def test_a_recipe_that_ships_devb_eide_is_caught(self):      # negative control: the check can fail
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "r"
            shutil.copytree(RECIPE, copy)
            with open(copy / "snippets" / "ifs_files.type_hp800g1", "a") as f:
                f.write("sbin/devb-eide\n")
            self.assertTrue(any("devb-eide" in p for p in problems(copy)))

    def test_a_wrapper_that_starts_ahci_is_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "r"
            shutil.copytree(RECIPE, copy)
            with open(copy / "misc" / "devb-usb-hp.sh", "a") as f:
                f.write("devb-ahci cam blk\n")
            self.assertTrue(any("devb-ahci" in p for p in problems(copy)))

    def test_the_block_driver_stand_in_is_the_usb_wrapper(self):
        text = (RECIPE / "snippets" / "definitions.type_hp800g1").read_text()
        self.assertRegex(text, r"(?m)^#define __DEVB_NAME__ devb-usb-hp\.sh$")
        self.assertRegex(text, r"(?m)^#define __NETDRIVER__ -d em$")
        self.assertRegex(text, r"(?m)^#define __NETDEVICE__ em0$")

    def test_build_script_and_wrappers_are_valid_shell(self):
        for path in (ROOT / "scripts" / "build_hp_image.sh", RECIPE / "misc" / "devb-usb-hp.sh", RECIPE / "misc" / "devb-ide-test.sh"):
            self.assertEqual(subprocess.run(["sh", "-n", str(path)]).returncode, 0, path.name)

    def test_the_ide_test_variant_is_not_in_the_usb_recipe_files(self):
        self.assertNotIn("devb-ide-test", (ROOT / "scripts" / "build_hp_image.sh").read_text().split("qemu-ide-test", 1)[0])


if __name__ == "__main__":
    unittest.main()
