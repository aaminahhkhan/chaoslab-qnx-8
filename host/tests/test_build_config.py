"""Q6: the QNX compiler variant follows the guest config; preflight names every missing prerequisite; the host code
needs no third-party package."""
import ast
import re
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HOST = Path(__file__).resolve().parents[1]
ROOT = HOST.parent
sys.path.insert(0, str(HOST))

import guest_config  # noqa: E402
import preflight  # noqa: E402


def cfg(arch):
    return guest_config.GuestConfig("a", 1, "root", arch, 2, True, "x")


class VariantTests(unittest.TestCase):
    def test_variant_follows_arch(self):
        self.assertEqual(cfg("x86_64").qcc_variant, "-Vgcc_ntox86_64")
        self.assertEqual(cfg("aarch64").qcc_variant, "-Vgcc_ntoaarch64le")

    def test_shell_exports_the_variant(self):
        self.assertIn("CHAOSLAB_QCC_VARIANT=-Vgcc_ntoaarch64le", guest_config.shell_exports(cfg("aarch64")))

    def test_campaign_compiles_with_the_configured_variant(self):
        import supervised_campaign
        seen = []
        orig = supervised_campaign.subprocess.run
        supervised_campaign.subprocess.run = lambda cmd, **kw: (seen.append(cmd), (_ for _ in ()).throw(StopIteration))[0]
        old = supervised_campaign.chaoslab._GUEST
        supervised_campaign.chaoslab._GUEST = cfg("aarch64")
        try:
            target = supervised_campaign.rules_module.load(supervised_campaign.DEFAULT_TARGET)
            with self.assertRaises(StopIteration), unittest.mock.patch.object(supervised_campaign, "checked", return_value=""):
                supervised_campaign.stage(target, Path(tempfile.mkdtemp()) / "supervised_smoke_abcd1234", __import__("contextlib").ExitStack())
        finally:
            supervised_campaign.subprocess.run = orig
            supervised_campaign.chaoslab._GUEST = old
        self.assertIn("-Vgcc_ntoaarch64le", seen[0])
        self.assertNotIn("-Vgcc_ntox86_64", seen[0])

    def test_no_literal_variant_outside_the_config(self):
        bad = [f"{p.relative_to(ROOT)}:{n}" for d in (HOST, ROOT / "scripts") for p in sorted(d.iterdir())
               if p.is_file() and p.suffix in (".py", ".sh") and p.name != "guest_config.py"
               for n, line in enumerate(p.read_text().splitlines(), 1) if "gcc_ntox86_64" in line or "gcc_ntoaarch64le" in line]
        self.assertEqual(bad, [])


class PreflightTests(unittest.TestCase):
    def ok(self, **kw):
        base = dict(version=(3, 12, 0), sdk_env_exists=True, have=lambda name: True, config_error=None)
        base.update(kw)
        return preflight.check(**base)

    def test_all_good_has_no_problems(self):
        self.assertEqual(self.ok(), [])

    def test_old_python_is_named_with_both_versions(self):
        problems = self.ok(version=(3, 10, 12))
        self.assertEqual(len(problems), 1)
        self.assertIn("3.10.12", problems[0])
        self.assertIn("3.11", problems[0])

    def test_every_missing_tool_is_listed_separately(self):
        problems = self.ok(have=lambda name: name == "ssh", sdk_env_exists=False)
        text = "\n".join(problems)
        for needle in ("qcc", "ssh-keygen", "SDK environment file"):
            self.assertIn(needle, text)
        self.assertNotIn("not found: ssh\n", text + "\n")

    def test_bad_guest_config_is_reported(self):
        self.assertIn("guest config", "\n".join(self.ok(config_error="targets/guest.toml: unknown key")))

    def test_main_exit_code_is_3_when_something_is_missing(self):
        self.assertEqual(preflight.exit_code(["x"]), 3)
        self.assertEqual(preflight.exit_code([]), 0)

    def test_the_chaoslab_wrapper_checks_python_before_importing_anything_else(self):
        text = (ROOT / "chaoslab").read_text()
        self.assertLess(text.index("preflight"), text.index("import chaoslab_cli"))


OPTIONAL = {"matplotlib"}  # PNG charts only; each use is guarded and must be named in requirements.txt


class StdlibOnlyTests(unittest.TestCase):
    def test_host_code_imports_only_the_standard_library_or_its_own_modules(self):
        local = {p.stem for p in HOST.glob("*.py")} | {p.stem for p in (ROOT / "scripts").glob("*.py")}
        third_party = set()
        for p in HOST.glob("*.py"):
            for node in ast.walk(ast.parse(p.read_text())):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module else []
                for n in names:
                    top = n.split(".")[0]
                    if top not in sys.stdlib_module_names and top not in local and top not in OPTIONAL:
                        third_party.add(f"{p.name}:{top}")
        self.assertEqual(sorted(third_party), [])

    def test_requirements_file_says_so_and_records_observed_versions(self):
        text = (ROOT / "requirements.txt").read_text()
        self.assertRegex(text, r"(?m)^# No required third-party Python packages")
        self.assertRegex(text, r"(?m)^# optional: matplotlib")
        self.assertRegex(text, r"(?m)^# python \d+\.\d+\.\d+")
        self.assertEqual([l for l in text.splitlines() if l.strip() and not l.startswith("#")], [])

    def test_every_unguarded_module_level_import_is_standard_library(self):
        local = {p.stem for p in HOST.glob("*.py")}
        bad = [f"{p.name}:{n.names[0].name}" for p in HOST.glob("*.py") for n in ast.parse(p.read_text()).body
               if isinstance(n, ast.Import) and n.names[0].name.split(".")[0] in OPTIONAL]
        self.assertEqual(bad, [], "optional packages must be imported inside the function that uses them")


class AbiCheckTests(unittest.TestCase):
    def test_abi_check_source_asserts_the_widths_the_time_math_relies_on(self):
        text = (ROOT / "target" / "tests" / "abi_check.c").read_text()
        for needle in ("sizeof(uint64_t) == 8", "sizeof(time_t) == 8", "sizeof(struct timespec)", "_Static_assert"):
            self.assertIn(needle, text)

    def test_build_script_builds_every_variant_into_its_own_folder(self):
        text = (ROOT / "scripts" / "build.sh").read_text()
        self.assertIn("build/$CHAOSLAB_GUEST_ARCH", text)
        self.assertNotIn("-o build/motor", text)


class CleanInstallScriptTests(unittest.TestCase):
    def test_script_clones_runs_preflight_and_the_suite(self):
        text = (ROOT / "scripts" / "clean_install_check.sh").read_text()
        for needle in ("git clone", "preflight.py", "unittest discover"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
