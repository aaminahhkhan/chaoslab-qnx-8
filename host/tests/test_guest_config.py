"""Q1: the guest address, port, architecture and vCPU expectation come from targets/guest.toml, not from code."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HOST = Path(__file__).resolve().parents[1]
ROOT = HOST.parent
sys.path.insert(0, str(HOST))

import guest_config  # noqa: E402

GOOD = '''address = "10.0.0.7"
port = 2227
ssh_user = "root"
arch = "aarch64"
expected_vcpus = 4
require_kvm = false
sdk_env = "~/qnx800/qnxsdp-env.sh"
'''


def write(text):
    d = tempfile.mkdtemp()
    p = Path(d) / "guest.toml"
    p.write_text(text)
    return p


class LoadTests(unittest.TestCase):
    def test_bundled_file_describes_the_existing_guest(self):
        c = guest_config.load(ROOT / "targets" / "guest.toml", environ={})
        self.assertEqual((c.address, c.port, c.arch, c.expected_vcpus, c.require_kvm),
                         ("127.0.0.1", 2226, "x86_64", 2, True))

    def test_another_guest_loads(self):
        c = guest_config.load(write(GOOD), environ={})
        self.assertEqual((c.address, c.port, c.arch, c.expected_vcpus, c.require_kvm), ("10.0.0.7", 2227, "aarch64", 4, False))

    def test_bad_files_are_rejected(self):
        cases = {
            "unknown key": GOOD + 'colour = "red"\n',
            "duplicate key": GOOD + 'port = 1\n',
            "missing port": GOOD.replace("port = 2227\n", ""),
            "bad arch": GOOD.replace("aarch64", "mips"),
            "port zero": GOOD.replace("2227", "0"),
            "port too big": GOOD.replace("2227", "70000"),
            "vcpus zero": GOOD.replace("expected_vcpus = 4", "expected_vcpus = 0"),
            "kvm not bool": GOOD.replace("false", '"no"'),
            "port as text": GOOD.replace("2227", '"2227"'),
            "empty address": GOOD.replace("10.0.0.7", ""),
        }
        for name, text in cases.items():
            with self.subTest(name), self.assertRaises(guest_config.ConfigError):
                guest_config.load(write(text), environ={})

    def test_environment_overrides_address_and_port(self):
        c = guest_config.load(write(GOOD), environ={"QIP": "10.9.9.9", "QPORT": "22"})
        self.assertEqual((c.address, c.port), ("10.9.9.9", 22))

    def test_bad_port_in_environment_is_rejected(self):
        for bad in ("abc", "0", "99999", ""):
            with self.subTest(bad), self.assertRaises(guest_config.ConfigError):
                guest_config.load(write(GOOD), environ={"QPORT": bad})

    def test_config_path_can_come_from_the_environment(self):
        p = write(GOOD)
        c = guest_config.load(environ={"CHAOSLAB_GUEST_CONFIG": str(p)})
        self.assertEqual(c.port, 2227)


class CheckEnvironmentTests(unittest.TestCase):
    def cfg(self, **kw):
        base = dict(address="a", port=1, ssh_user="root", arch="x86_64", expected_vcpus=2, require_kvm=True, sdk_env="x")
        base.update(kw)
        return guest_config.GuestConfig(**base)

    def test_match_passes(self):
        guest_config.check_environment(self.cfg(), {"accelerator": {"enabled": True, "vcpus": 2}})

    def test_vcpu_mismatch_is_refused_with_both_numbers(self):
        with self.assertRaisesRegex(guest_config.GuestMismatch, "found 4.*expects 2"):
            guest_config.check_environment(self.cfg(), {"accelerator": {"enabled": True, "vcpus": 4}})

    def test_kvm_required_but_off_or_unknown_is_refused(self):
        for acc in ({"enabled": False, "vcpus": 2}, None, {}):
            with self.subTest(acc), self.assertRaises(guest_config.GuestMismatch):
                guest_config.check_environment(self.cfg(), {"accelerator": acc})

    def test_unknown_vcpu_count_is_never_assumed_to_match(self):
        with self.assertRaisesRegex(guest_config.GuestMismatch, "cannot confirm"):
            guest_config.check_environment(self.cfg(require_kvm=False), {"accelerator": None})

    def test_no_kvm_requirement_accepts_a_matching_count(self):
        guest_config.check_environment(self.cfg(require_kvm=False, expected_vcpus=4), {"accelerator": {"enabled": False, "vcpus": 4}})


class ShellTests(unittest.TestCase):
    def run_shell(self, env_extra):
        env = {k: v for k, v in os.environ.items() if k not in ("QIP", "QPORT")}
        env.update(env_extra)
        out = subprocess.run([sys.executable, str(HOST / "guest_config.py"), "--shell"], capture_output=True, text=True, env=env, check=True).stdout
        return subprocess.run(["bash", "-c", out + '\necho "$QIP:$QPORT"'], capture_output=True, text=True, env=env, check=True).stdout.strip()

    def test_shell_exports_the_config_values(self):
        self.assertEqual(self.run_shell({}), "127.0.0.1:2226")

    def test_shell_keeps_values_the_user_already_set(self):
        self.assertEqual(self.run_shell({"QIP": "10.1.1.1", "QPORT": "2299"}), "10.1.1.1:2299")


class NoHardcodeTests(unittest.TestCase):
    ALLOWED = {"guest_config.py"}

    def files(self):
        for d in (HOST, ROOT / "scripts"):
            for p in sorted(d.iterdir()):
                if p.is_file() and p.suffix in (".py", ".sh") and p.name not in self.ALLOWED:
                    yield p

    def test_no_literal_guest_port_or_default_address_outside_the_config(self):
        bad = [f"{p.relative_to(ROOT)}:{n}" for p in self.files() for n, line in enumerate(p.read_text().splitlines(), 1)
               if re.search(r"\b2226\b|192\.168\.122\.", line)]
        self.assertEqual(bad, [])

    def test_no_script_pins_the_guest_with_a_literal_comparison(self):
        bad = [str(p.relative_to(ROOT)) for p in self.files() if re.search(r"QIP\s*==\s*127\.0\.0\.1", p.read_text())]
        self.assertEqual(bad, [])


class CampaignGuardTests(unittest.TestCase):
    def test_a_guest_on_another_port_is_not_refused_by_a_hardcoded_lock(self):
        import supervised_campaign

        class Reached(Exception):
            pass

        env = {"QIP": "10.0.0.7", "QPORT": "2227", "CHAOSLAB_RESULTS": tempfile.mkdtemp()}
        with mock.patch.dict(os.environ, env), mock.patch.object(supervised_campaign, "record_environment", side_effect=Reached):
            with self.assertRaises(Reached):
                supervised_campaign.main(["--smoke"])

    def test_a_vcpu_mismatch_stops_the_campaign_before_any_trial(self):
        import supervised_campaign

        def fake_env(path):
            Path(path).write_text('{"accelerator": {"enabled": true, "vcpus": 8}}')

        env = {"QIP": "127.0.0.1", "QPORT": "2226", "CHAOSLAB_RESULTS": tempfile.mkdtemp()}
        with mock.patch.dict(os.environ, env), mock.patch.object(supervised_campaign, "record_environment", side_effect=fake_env), \
                mock.patch.object(supervised_campaign, "checked", side_effect=AssertionError("must not reach the guest")):
            with self.assertRaisesRegex(guest_config.GuestMismatch, "found 8"):
                supervised_campaign.main(["--smoke"])


if __name__ == "__main__":
    unittest.main()
