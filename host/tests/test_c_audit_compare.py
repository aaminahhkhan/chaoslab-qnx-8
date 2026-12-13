"""Q2: analyser findings are compared with a written baseline. A finding that is not in the baseline fails; a baseline
entry needs a status and a reason; an entry that no longer matches any finding is reported; open entries never read as clean."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import c_audit_compare as cac  # noqa: E402

TIDY = ("/home/x/chaoslab-qnx/target/a.c:10:3: error: the value returned should not be disregarded [cert-err33-c,-warnings-as-errors]\n"
        "    10 |   fflush(stdout);\n"
        "/home/x/chaoslab-qnx/target/b.c:5:1: error: narrowing [bugprone-narrowing-conversions,-warnings-as-errors]\n"
        "/home/x/qnx800/target/qnx/usr/include/sys/foo.h:1:1: warning: system header noise [cert-err33-c]\n")
CPP = "target/c.c:7:2: error: Uninitialized variable [legacyUninitvar]\n   code\n   ^\n"


def baseline(*rows):
    return "\n".join(rows) + "\n"


class ParseTests(unittest.TestCase):
    def test_tidy_findings_are_keyed_by_repo_path_and_check_without_the_error_flag(self):
        self.assertEqual(sorted(cac.parse_tidy(TIDY)), [("target/a.c", "cert-err33-c"), ("target/b.c", "bugprone-narrowing-conversions")])

    def test_cppcheck_findings_are_keyed_by_id(self):
        self.assertEqual(cac.parse_cppcheck(CPP), {("target/c.c", "legacyUninitvar")})

    def test_system_header_findings_are_not_ours(self):
        self.assertNotIn(("/home/x/qnx800/target/qnx/usr/include/sys/foo.h", "cert-err33-c"), cac.parse_tidy(TIDY))


class CompareTests(unittest.TestCase):
    ok_rows = ["target/a.c | cert-err33-c | accepted | marker output; the host parser reports a missing line as INCONCLUSIVE",
               "target/b.c | bugprone-narrowing-conversions | open | C-8: rcvid stored in int"]

    def run_compare(self, findings, rows):
        return cac.compare(findings, cac.load_baseline(baseline(*rows)))

    def findings(self):
        return cac.parse_tidy(TIDY)

    def test_everything_baselined_with_an_open_entry_is_exit_3_not_0(self):
        result = self.run_compare(self.findings(), self.ok_rows)
        self.assertEqual((result.new, result.stale, result.open), ([], [], [("target/b.c", "bugprone-narrowing-conversions")]))
        self.assertEqual(result.exit_code, 3)

    def test_all_accepted_is_exit_0(self):
        rows = [self.ok_rows[0], self.ok_rows[1].replace("| open |", "| accepted |")]
        self.assertEqual(self.run_compare(self.findings(), rows).exit_code, 0)

    def test_a_new_finding_fails(self):
        result = self.run_compare(self.findings() | {("target/new.c", "cert-err34-c")}, self.ok_rows)
        self.assertEqual(result.new, [("target/new.c", "cert-err34-c")])
        self.assertEqual(result.exit_code, 1)

    def test_a_stale_baseline_entry_fails(self):
        result = self.run_compare({("target/a.c", "cert-err33-c")}, self.ok_rows)
        self.assertEqual(result.stale, [("target/b.c", "bugprone-narrowing-conversions")])
        self.assertEqual(result.exit_code, 1)

    def test_bad_baseline_rows_are_rejected(self):
        for row in ("target/a.c | cert-err33-c | accepted |", "target/a.c | cert-err33-c | maybe | some reason that is long enough",
                    "target/a.c | cert-err33-c | accepted | short", "only | three | fields"):
            with self.subTest(row), self.assertRaises(ValueError):
                cac.load_baseline(baseline(row))

    def test_duplicate_baseline_rows_are_rejected(self):
        with self.assertRaises(ValueError):
            cac.load_baseline(baseline(self.ok_rows[0], self.ok_rows[0]))


class ScriptTests(unittest.TestCase):
    def test_command_line_exit_codes(self):
        d = Path(tempfile.mkdtemp())
        (d / "tidy.log").write_text(TIDY)
        (d / "cpp.log").write_text(CPP)
        (d / "base.txt").write_text(baseline(*CompareTests.ok_rows,
                                             "target/c.c | legacyUninitvar | accepted | the variable is written by snprintf here, so it is not read first"))
        run = lambda: subprocess.run([sys.executable, str(ROOT / "scripts" / "c_audit_compare.py"), "--baseline", str(d / "base.txt"),
                                      "--tidy", str(d / "tidy.log"), "--cppcheck", str(d / "cpp.log")], capture_output=True, text=True)
        first = run()
        self.assertEqual(first.returncode, 3, first.stdout + first.stderr)
        (d / "cpp.log").write_text(CPP + "target/d.c:1:1: error: x [nullPointer]\n")
        self.assertEqual(run().returncode, 1)


if __name__ == "__main__":
    unittest.main()
