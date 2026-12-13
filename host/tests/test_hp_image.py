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


def wrapper_problems(text):
    """The two mistakes of the first HP try: devb-umass without plug-and-play (it exits when the stick is not enumerated yet), and waiting for
    a disk name (/dev/umass0) that devb-umass never creates (its disks are /dev/hd0 ...)."""
    found = []
    code = "\n".join(l.split("#", 1)[0] for l in text.splitlines())
    if not re.search(r"devb-umass\s+cam\s+pnp\b", code):
        found.append("devb-umass is not started with `cam pnp`")
    if re.search(r"/dev/umass", code):
        found.append("waits for /dev/umass..., which devb-umass does not create")
    if not re.search(r"waitfor\s+/dev/hd0\b", code):
        found.append("does not wait for /dev/hd0")
    for tool in ("slay", "sleep"):
        if not re.search(rf"\b{tool}\b", code):
            found.append(f"no {tool} (needed for the retry with other USB controller settings)")
    return found


class HpWrapperTests(unittest.TestCase):
    def test_the_wrapper_uses_pnp_and_the_hd0_name(self):
        self.assertEqual(wrapper_problems((RECIPE / "misc" / "devb-usb-hp.sh").read_text()), [])

    def test_the_first_try_wrapper_is_caught(self):          # negative control, the script the HP actually ran
        first_try = "io-usb-otg -d hcd-ehci -d hcd-xhci\nwaitfor /dev/usb 20\ndevb-umass \"$@\"\nwaitfor /dev/umass0 60\nln -sP /dev/umass0 /dev/hd0\n"
        found = wrapper_problems(first_try)
        self.assertTrue(any("cam pnp" in p for p in found))
        self.assertTrue(any("/dev/umass" in p for p in found))

    def test_the_wrapper_tries_each_usb_controller_setting(self):
        text = (RECIPE / "misc" / "devb-usb-hp.sh").read_text()
        for setting in ("-d hcd-ehci -d hcd-xhci", "-d hcd-ehci", "-d hcd-xhci"):
            self.assertRegex(text, rf"(?m)^try_usb \w+ {re.escape(setting)} && exit 0$", setting)
        self.assertRegex(text, r'(?m)^\s+io-usb-otg "\$@"$')   # the attempts really start the stack with their arguments


def mount_problems(text):
    """Second HP try: the disk was found, but every qnx6 mount failed with 'Read-only file system', because a USB stick cannot flush its cache and
    fs-qnx6 refuses read/write then (sync=mandatory is its default). The wrapper must mount the three partitions itself with sync=optional."""
    code = "\n".join(l.split("#", 1)[0] for l in text.splitlines())
    found = []
    for part, point in (("hd0t177", "/boot"), ("hd0t178", "/system"), ("hd0t179", "/data")):
        pat = rf"(?m)^\s*mount -t qnx6 -o [\w,=]*sync=optional[\w,=]* /dev/{part} {point}\b"
        if not re.search(pat, code):
            found.append(f"{point} is not mounted with sync=optional")
    return found


class HpMountTests(unittest.TestCase):
    def test_the_wrapper_mounts_with_sync_optional(self):
        self.assertEqual(mount_problems((RECIPE / "misc" / "devb-usb-hp.sh").read_text()), [])

    def test_the_ide_test_variant_does_the_same_mounts(self):   # so the QEMU run exercises the same lines
        self.assertEqual(mount_problems((RECIPE / "misc" / "devb-ide-test.sh").read_text()), [])

    def test_negative_control(self):
        self.assertEqual(len(mount_problems("mount -t qnx6 /dev/hd0t178 /system\n")), 3)


def netcheck_problems(wrapper, script):
    """Third HP boot: the machine booted but was not found on the network, and its keyboard cannot type (no USB keyboard driver). The image must show
    its own network state on the screen, repeatedly, so a photo says why."""
    found = []
    wcode = "\n".join(l.split("#", 1)[0] for l in wrapper.splitlines())
    scode = "\n".join(l.split("#", 1)[0] for l in script.splitlines())
    if not re.search(r"(?m)^\s*on -d -t /dev/con1 /proc/boot/hp-netcheck\.sh\b", wcode):
        found.append("the wrapper does not start hp-netcheck.sh on the console")
    for need in ("ifconfig em0", "while ", "sleep "):
        if need not in scode:
            found.append(f"hp-netcheck.sh lacks `{need}`")
    return found


class HpNetcheckTests(unittest.TestCase):
    def _read(self, name):
        return (RECIPE / "misc" / name).read_text() if (RECIPE / "misc" / name).exists() else ""

    def test_wrapper_and_script(self):
        self.assertEqual(netcheck_problems(self._read("devb-usb-hp.sh"), self._read("hp-netcheck.sh")), [])

    def test_ide_variant_also_starts_it(self):
        self.assertEqual(netcheck_problems(self._read("devb-ide-test.sh"), self._read("hp-netcheck.sh")), [])

    def test_negative_control(self):
        self.assertEqual(len(netcheck_problems("echo hi\n", "echo hi\n")), 4)

    def test_the_script_is_in_the_boot_image_list(self):
        self.assertIn("hp-netcheck.sh=local/misc_files/hp-netcheck.sh", (RECIPE / "snippets" / "ifs_files.type_hp800g1").read_text())


class HpStaticFallbackTests(unittest.TestCase):
    """Fifth HP boot: the router never answered DHCP on the wired socket, so the HP kept a link-local 169.254 address and could not be reached.
    The image must wait for a lease and, if none comes, use the fixed address from hardware/hp800g1/network.conf (not hard-coded in the script)."""
    def _conf(self):
        out = {}
        for line in (RECIPE / "network.conf").read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                k, _, v = line.partition("=")
                out[k] = v
        return out

    def test_conf_has_exactly_the_needed_keys(self):
        self.assertEqual(sorted(self._conf()), ["HP_DHCP_WAIT", "HP_GATEWAY", "HP_IP", "HP_NETMASK"])

    def test_conf_values_are_well_formed(self):
        c = self._conf()
        for k in ("HP_IP", "HP_NETMASK", "HP_GATEWAY"):
            self.assertRegex(c[k], r"^\d{1,3}(\.\d{1,3}){3}$", k)
        self.assertTrue(c["HP_DHCP_WAIT"].isdigit())

    def test_script_reads_the_conf_and_applies_it(self):
        text = "\n".join(l.split("#", 1)[0] for l in (RECIPE / "misc" / "hp-net-fixup.sh").read_text().splitlines())
        for need in (". /proc/boot/hp-network.conf", "$HP_IP", "$HP_GATEWAY", "$HP_DHCP_WAIT", "slay dhcpcd", "route add default"):
            self.assertIn(need, text)
        self.assertNotRegex(text, r"\b192\.168\.\d+\.\d+\b")          # no address typed into the script itself

    def test_wrapper_starts_it_and_the_image_carries_it(self):
        self.assertIn("/proc/boot/hp-net-fixup.sh", (RECIPE / "misc" / "devb-usb-hp.sh").read_text())
        self.assertIn("/proc/boot/hp-net-fixup.sh", (RECIPE / "misc" / "devb-ide-test.sh").read_text())
        ifs = (RECIPE / "snippets" / "ifs_files.type_hp800g1").read_text()
        self.assertIn("hp-net-fixup.sh=local/misc_files/hp-net-fixup.sh", ifs)
        self.assertIn("hp-network.conf=local/misc_files/hp-network.conf", ifs)


class HpReachCheckTests(unittest.TestCase):
    """Sixth boot: the HP has its fixed address but the laptop cannot reach it. The status page must show whether the HP itself can reach the
    router (gateway from network.conf), so one photo separates 'router blocks the HP' from 'router blocks the laptop'."""
    def test_netcheck_pings_the_gateway_from_the_conf_and_shows_the_arp_table(self):
        text = "\n".join(l.split("#", 1)[0] for l in (RECIPE / "misc" / "hp-netcheck.sh").read_text().splitlines())
        for need in (". /proc/boot/hp-network.conf", "ping -c 1", "$HP_GATEWAY", "arp -an"):
            self.assertIn(need, text)
        self.assertNotRegex(text, r"\b192\.168\.\d+\.\d+\b")
