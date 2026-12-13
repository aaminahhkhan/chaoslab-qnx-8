"""Q2: every C file is covered by the audit script and by the written review, suppressions are justified, the audit
fails closed when a tool is missing, and the malformed-message fuzz client exists with its guest script."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "scripts" / "c_audit.sh"
REVIEW = ROOT / "evidence" / "c_audit" / "review.md"
SUPPRESSIONS = ROOT / "evidence" / "c_audit" / "suppressions.md"


def c_files():
    return sorted(str(p.relative_to(ROOT)) for pat in ("target/*.c", "target/tests/*.c") for p in ROOT.glob(pat))


class AuditScriptTests(unittest.TestCase):
    def test_script_exists_and_uses_werror_on_both_architectures(self):
        text = AUDIT.read_text()
        for needle in ("-Wall -Wextra -Werror", "QCC_VARIANTS", "target/*.c", "target/tests/*.c",
                       "cppcheck", "clang-tidy", "motor_under_test.c"):
            self.assertIn(needle, text)

    def test_script_never_reports_ok_when_a_tool_is_missing(self):
        text = AUDIT.read_text()
        self.assertIn("NOT RUN", text)
        self.assertRegex(text, r"exit 2")  # INCONCLUSIVE, never 0

    def test_missing_tools_give_exit_2_not_0(self):
        import os
        import shutil
        bin_dir = Path(tempfile.mkdtemp())
        for tool in ("bash", "python3", "mktemp", "rm", "cp", "tee", "dirname", "mkdir", "find", "grep", "cat", "head", "env"):
            found = shutil.which(tool)
            if found:
                (bin_dir / tool).symlink_to(found)
        env = {"PATH": str(bin_dir), "HOME": os.environ["HOME"], "CHAOSLAB_C_AUDIT_SKIP_COMPILE": "1",
               "CHAOSLAB_C_AUDIT_OUT": tempfile.mkdtemp()}
        result = subprocess.run([str(bin_dir / "bash"), str(AUDIT)], capture_output=True, text=True, env=env, cwd=ROOT)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("cppcheck: NOT RUN", result.stdout)
        self.assertIn("clang-tidy: NOT RUN", result.stdout)

    def test_clang_tidy_config_exists(self):
        self.assertTrue((ROOT / ".clang-tidy").is_file())


class ReviewCoverageTests(unittest.TestCase):
    def test_every_c_file_has_a_row_in_the_review(self):
        text = REVIEW.read_text()
        missing = [f for f in c_files() if f"`{f}`" not in text]
        self.assertEqual(missing, [])

    def test_every_row_states_its_review_depth(self):
        for line in REVIEW.read_text().splitlines():
            if line.startswith("| `target/"):
                self.assertRegex(line, r"\| (full read|call-site scan) \|", line)

    def test_every_finding_has_a_status(self):
        findings = [l for l in REVIEW.read_text().splitlines() if l.startswith("| C-")]
        self.assertGreaterEqual(len(findings), 1)
        for line in findings:
            self.assertRegex(line, r"\| (fixed|open|accepted) \|", line)

    def test_claims_in_the_review_pass_the_linter(self):
        import sys
        sys.path.insert(0, str(ROOT / "host"))
        import claims_lint
        self.assertEqual(claims_lint.lint(REVIEW.read_text()), [])


class SuppressionTests(unittest.TestCase):
    def test_every_suppression_has_a_reason(self):
        text = SUPPRESSIONS.read_text()
        entries = re.findall(r"(?m)^- `([^`]+)`(.*)$", text)
        for name, rest in entries:
            self.assertGreater(len(rest.strip()), 20, f"suppression {name} has no justification")
        sources = AUDIT.read_text() + (ROOT / ".clang-tidy").read_text()
        for suppressed in re.findall(r"--suppress=([A-Za-z0-9_\-.*]+)", sources):
            self.assertIn(f"`{suppressed}`", text, f"{suppressed} is suppressed in code but not justified")


class FuzzTests(unittest.TestCase):
    def test_fuzz_client_covers_the_malformed_cases(self):
        text = (ROOT / "target" / "tests" / "chaoslab_rm_fuzz.c").read_text()
        for needle in ("zero_length", "one_over_max", "oversize", "embedded_nul", "high_bit", "double_newline",
                       "read_control", "write_status", "huge_offset", "valid_after"):
            self.assertIn(needle, text)

    def test_guest_script_checks_counters_and_liveness(self):
        text = (ROOT / "scripts" / "test_q2_resmgr_fuzz.sh").read_text() + (ROOT / "scripts" / "q2_fuzz_verdict.py").read_text()
        for needle in ("chaoslab_rm_fuzz", "rejected_malformed", "FUZZ_SUMMARY", "state"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
