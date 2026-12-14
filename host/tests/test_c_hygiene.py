"""Defects found in review of the C sources: a strict number parser (compiled and run with the host gcc as a unit test,
never a verdict), and exact checks that the fixed code patterns are in place."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "target"

HARNESS = r'''
#include <stdio.h>
#include "strict_parse.h"
static int check(const char *text, int expect_ok, unsigned expect_value)
{
    unsigned value = 777;
    const int ok = strict_parse_u32(text, &value) == 0;
    if (ok != expect_ok || (ok && value != expect_value)) { printf("BAD %s\n", text ? text : "(null)"); return 1; }
    return 0;
}
int main(void)
{
    int bad = 0;
    bad |= check("0", 1, 0);
    bad |= check("5000", 1, 5000);
    bad |= check("4294967295", 1, 4294967295u);
    bad |= check("4294967296", 0, 0);       /* too big */
    bad |= check("-1", 0, 0);               /* negative would wrap with atoi */
    bad |= check("+5", 0, 0);
    bad |= check("12abc", 0, 0);
    bad |= check(" 5", 0, 0);
    bad |= check("5 ", 0, 0);
    bad |= check("", 0, 0);
    bad |= check(NULL, 0, 0);
    bad |= check("0x10", 0, 0);
    puts(bad ? "FAILED" : "ALL OK");
    return bad;
}
'''


class StrictParseTests(unittest.TestCase):
    def test_parser_accepts_only_plain_unsigned_numbers(self):
        self.assertTrue((TARGET / "strict_parse.h").is_file(), "target/strict_parse.h is missing")
        gcc = shutil.which("gcc") or shutil.which("cc")
        if not gcc:
            self.skipTest("no host C compiler")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "t.c"
            src.write_text(HARNESS)
            exe = Path(tmp) / "t"
            build = subprocess.run([gcc, "-Wall", "-Wextra", "-Werror", f"-I{TARGET}", "-o", str(exe), str(src)],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout)
            self.assertEqual(run.stdout.strip(), "ALL OK")


class SourcePatternTests(unittest.TestCase):
    def text(self, rel):
        return (ROOT / rel).read_text()

    def test_no_atoi_in_target_code(self):
        for path in sorted(TARGET.rglob("*.[ch]")):
            self.assertIsNone(re.search(r"\batoi\s*\(", path.read_text()), f"{path.name} uses atoi")

    def test_generic_injector_uses_the_strict_parser(self):
        text = self.text("target/chaoslab_inject.c")
        self.assertIn('#include "strict_parse.h"', text)
        self.assertIn("strict_parse_u32(argv[3]", text)

    def test_main_build_uses_werror_like_the_docs_say(self):
        flags = re.search(r'^FLAGS="([^"]*)"', self.text("scripts/build.sh"), re.M)
        self.assertIsNotNone(flags)
        self.assertIn("-Werror", flags.group(1).split())

    def test_posix_spawn_result_is_returned_not_errno(self):
        text = self.text("target/chaoslab_rm.c")
        self.assertNotIn("return errno ? errno : EAGAIN", text)
        self.assertRegex(text, r"const int spawn_rc = posix_spawn\(&hogs\[hog_count\]")

    def test_map_shared_closes_its_descriptor_and_has_no_unused_writable_flag(self):
        text = self.text("target/chaoslab_rm.c")
        body = text[text.index("static const void *map_shared"):text.index("static int parse_args")]
        self.assertNotIn("writable", body)
        self.assertIn("close(fd)", body.split("fstat")[1].split("mmap")[0], "descriptor not closed on the fstat/size failure path")

    def test_thread_attribute_calls_are_checked(self):
        for line in self.text("target/chaoslab_rm.c").splitlines():
            stripped = line.strip()
            if re.search(r"pthread_attr_\w+\(", stripped):
                self.assertRegex(stripped, r"(!=|==|<|>)\s*0", f"result not compared: {stripped}")

    def test_supervisor_closes_and_unlinks_the_ring_on_setup_failure(self):
        text = self.text("target/safety_supervisor.c")
        block = text[text.index("ftruncate(ring_fd"):text.index("fr_init(state.ring")]
        self.assertGreaterEqual(block.count("close(ring_fd)"), 2)
        self.assertGreaterEqual(block.count("shm_unlink(ring_name)"), 2)


if __name__ == "__main__":
    unittest.main()
