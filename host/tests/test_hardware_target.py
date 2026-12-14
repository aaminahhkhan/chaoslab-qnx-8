"""A target that is real hardware (require_kvm = false) must run without any QEMU control socket: the campaign script must not borrow the VM's socket,
and the processor count must come from the machine itself, confirmed exactly (a missing or unreadable count is refused, never assumed)."""
import os
import tempfile
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import guest_config
import run_fingerprint

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "run_supervised_campaign.sh"

PIDIN_HP = """CPU:X86_64 Release:8.0.0  FreeMem:7815MB/8082MB BootTime:Dec 13 17:43:51 UTC 2026
Processes: 26, Threads: 144
Processor1: 197294 Core i7/5/3 Stepping 3 3500MHz FPU
Processor2: 197294 Core i7/5/3 Stepping 3 3500MHz FPU
Processor3: 197294 Core i7/5/3 Stepping 3 3500MHz FPU
Processor4: 197294 Core i7/5/3 Stepping 3 3500MHz FPU
"""


def hardware_config():
    return guest_config.GuestConfig(address="192.0.2.7", port=22, ssh_user="root", arch="x86_64", expected_vcpus=4, require_kvm=False, sdk_env="x")


class CpuCountTests(unittest.TestCase):
    def test_counts_processor_lines(self):
        self.assertEqual(run_fingerprint.guest_cpu_count(PIDIN_HP), 4)

    def test_no_processor_lines_is_none(self):
        self.assertIsNone(run_fingerprint.guest_cpu_count("CPU:X86_64 Release:8.0.0\nProcesses: 3\n"))

    def test_a_quoted_or_indented_false_positive_is_not_counted(self):
        self.assertIsNone(run_fingerprint.guest_cpu_count('echo "Processor1: x"\n  Processor2: y\n'))

    def test_duplicate_numbering_is_refused(self):
        self.assertIsNone(run_fingerprint.guest_cpu_count("Processor1: a\nProcessor1: b\n"))


class HardwareCheckTests(unittest.TestCase):
    def test_hardware_accepts_the_guest_reported_count(self):
        guest_config.check_environment(hardware_config(), {"accelerator": None, "guest_cpus": 4})

    def test_hardware_refuses_another_count(self):
        with self.assertRaises(guest_config.GuestMismatch):
            guest_config.check_environment(hardware_config(), {"accelerator": None, "guest_cpus": 2})

    def test_hardware_refuses_a_missing_count(self):
        with self.assertRaises(guest_config.GuestMismatch):
            guest_config.check_environment(hardware_config(), {"accelerator": None})

    def test_a_kvm_config_is_unchanged_and_still_needs_the_accelerator(self):
        vm = guest_config.GuestConfig(address="127.0.0.1", port=2226, ssh_user="root", arch="x86_64", expected_vcpus=2, require_kvm=True, sdk_env="x")
        with self.assertRaises(guest_config.GuestMismatch):
            guest_config.check_environment(vm, {"accelerator": None, "guest_cpus": 2})
        guest_config.check_environment(vm, {"accelerator": {"enabled": True, "vcpus": 2}})


class ScriptTests(unittest.TestCase):
    def _qmp_seen_by_the_python_program(self, config_file, parent_qmp=None):
        text = SCRIPT.read_text().replace("exec python3 host/supervised_campaign.py", 'echo "QMP=[${CHAOSLAB_QMP_SOCKET:-}]"; exec true').replace("${BASH_SOURCE[0]}", str(SCRIPT))
        env = {k: v for k, v in os.environ.items() if k not in ("CHAOSLAB_QMP_SOCKET", "QIP", "QPORT")}
        env["CHAOSLAB_GUEST_CONFIG"] = str(config_file)
        home = Path(tempfile.mkdtemp())                  # the script sources ~/qnx800/qnxsdp-env.sh, which only exists with the SDK installed
        (home / "qnx800").mkdir()
        (home / "qnx800" / "qnxsdp-env.sh").write_text("")
        env["HOME"] = str(home)
        if parent_qmp:                       # the shell a VM run starts from already has the VM's socket exported
            env["CHAOSLAB_QMP_SOCKET"] = parent_qmp
        out = subprocess.run(["bash", "-c", text], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return [l for l in out.stdout.splitlines() if l.startswith("QMP=")][-1]

    def test_the_vm_config_still_gets_the_vm_socket(self):
        self.assertIn("qmp.sock", self._qmp_seen_by_the_python_program(ROOT / "targets" / "guest.toml"))

    def test_the_hardware_config_gets_no_socket(self):
        self.assertEqual(self._qmp_seen_by_the_python_program(ROOT / "targets" / "guest_hp.toml"), "QMP=[]")

    def test_the_hardware_config_drops_a_socket_inherited_from_a_vm_shell(self):
        self.assertEqual(self._qmp_seen_by_the_python_program(ROOT / "targets" / "guest_hp.toml", parent_qmp="/vm/qmp.sock"), "QMP=[]")

    def test_the_vm_config_keeps_the_socket_it_was_given(self):
        self.assertEqual(self._qmp_seen_by_the_python_program(ROOT / "targets" / "guest.toml", parent_qmp="/vm/qmp.sock"), "QMP=[/vm/qmp.sock]")


if __name__ == "__main__":
    unittest.main()


class ReportLineTests(unittest.TestCase):
    """The report line about the environment must describe what the run really used, never claim a VM for real hardware."""
    def test_vm_line_is_unchanged(self):
        import evidence_report
        line = evidence_report.fingerprint_line({"sha256": "ab", "content": {"accelerator": {"enabled": True, "vcpus": 2}}})
        self.assertEqual(line, "- Environment fingerprint sha256: ab (QEMU/KVM, two-vCPU guest: accelerator enabled True, vCPUs 2)")

    def test_hardware_line_says_real_hardware_and_the_count(self):
        import evidence_report
        line = evidence_report.fingerprint_line({"sha256": "cd", "content": {"accelerator": None, "guest_cpus": 4, "qemu_process": None}})
        self.assertIn("real hardware", line)
        self.assertIn("4 processors", line)
        self.assertNotIn("QEMU", line)
        self.assertNotIn("KVM", line)

    def test_hardware_line_with_unknown_count_says_unknown(self):
        import evidence_report
        line = evidence_report.fingerprint_line({"sha256": "cd", "content": {"accelerator": None, "guest_cpus": None}})
        self.assertIn("processor count NOT confirmed", line)
