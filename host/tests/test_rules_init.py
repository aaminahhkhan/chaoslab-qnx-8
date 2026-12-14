"""`chaoslab init` writes a starter rules file from explicit answers. Nothing is guessed: the limit must be given, nothing
is written unless the result loads through the strict rules loader, and an existing file is never overwritten."""
import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path

import chaoslab_cli
import rules
import rules_init
import wording_guard

ANSWERS = dict(name="valve_guard", planner_source="feeder.c", build_source="guard.c", build_name="guard_fixed",
               safe_file="/tmp/valve_safe", planner_ready="^FEEDER_READY$", build_ready="^GUARD_READY$", limit_ms=60)


def workdir():
    d = Path(tempfile.mkdtemp())
    (d / "feeder.c").write_text("int main(void){return 0;}\n")
    (d / "guard.c").write_text("int main(void){return 0;}\n")
    (d / "guard_bad.c").write_text("int main(void){return 0;}\n")
    return d


class DraftTests(unittest.TestCase):
    def test_a_complete_answer_set_loads_through_the_strict_loader(self):
        d = workdir()
        text = rules_init.draft(**ANSWERS)
        (d / "valve.toml").write_text(text)
        target = rules.load(d / "valve.toml")
        self.assertEqual(target.name, "valve_guard")
        self.assertEqual([b["name"] for b in target.builds], ["guard_fixed"])

    def test_the_limit_is_the_users_and_is_written_as_given(self):
        text = rules_init.draft(**dict(ANSWERS, limit_ms=75))
        self.assertRegex(text, r"limit_ms = 75\b")
        self.assertNotRegex(text, r"limit_ms = 50\b")

    def test_a_planted_bug_build_is_added_only_when_asked_for(self):
        text = rules_init.draft(**dict(ANSWERS, planted_source="guard_bad.c", planted_name="guard_bad"))
        d = workdir()
        (d / "valve.toml").write_text(text)
        roles = {b["name"]: b["role"] for b in rules.load(d / "valve.toml").builds}
        self.assertEqual(roles, {"guard_bad": "planted_bug", "guard_fixed": "candidate"})

    def test_missing_or_bad_answers_are_refused_not_defaulted(self):
        for bad in (dict(limit_ms=None), dict(limit_ms=0), dict(limit_ms=-5), dict(limit_ms=True), dict(limit_ms="60"),
                    dict(name="bad name!"), dict(safe_file="/etc/passwd"), dict(safe_file="relative_file"),
                    dict(planner_ready="("), dict(build_name="")):
            with self.subTest(bad):
                with self.assertRaises(rules_init.InitError):
                    rules_init.draft(**dict(ANSWERS, **bad))

    def test_the_draft_says_who_chose_the_limit_and_that_it_is_only_a_start(self):
        text = rules_init.draft(**ANSWERS)
        self.assertIn("chosen by the person who ran chaoslab init", text)
        self.assertIn("min_trials", text)

    def test_no_wording_about_who_or_what_wrote_the_file_beyond_the_tool(self):
        self.assertEqual(wording_guard.flagged(rules_init.draft(**ANSWERS)), [])


class WriteTests(unittest.TestCase):
    def test_write_creates_a_file_that_loads_and_refuses_to_overwrite(self):
        d = workdir()
        out = d / "valve.toml"
        rules_init.write(out, **ANSWERS)
        self.assertEqual(rules.load(out).name, "valve_guard")
        before = out.read_bytes()
        with self.assertRaises(rules_init.InitError):
            rules_init.write(out, **ANSWERS)
        self.assertEqual(out.read_bytes(), before)

    def test_nothing_is_written_when_the_sources_are_missing(self):
        d = workdir()
        out = d / "valve.toml"
        with self.assertRaises(rules_init.InitError):
            rules_init.write(out, **dict(ANSWERS, build_source="missing.c"))
        self.assertFalse(out.exists())
        self.assertEqual([p.name for p in d.iterdir() if p.suffix == ".tmp"], [])


class DocsTests(unittest.TestCase):
    def test_the_readme_tells_the_reader_the_command_exists(self):
        self.assertIn("./chaoslab init --help", (Path(__file__).resolve().parents[2] / "README.md").read_text())


class CliTests(unittest.TestCase):
    ARGV = ["init", "--name", "valve_guard", "--planner-source", "feeder.c", "--build-source", "guard.c", "--build-name",
            "guard_fixed", "--safe-file", "/tmp/valve_safe", "--planner-ready", "^FEEDER_READY$", "--build-ready",
            "^GUARD_READY$", "--limit-ms", "60"]

    def test_init_writes_and_prints_the_next_step(self):
        d = workdir()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = chaoslab_cli.main(self.ARGV + ["--out", str(d / "valve.toml")])
        self.assertEqual(code, 0)
        self.assertIn("chaoslab run", out.getvalue())
        self.assertEqual(rules.load(d / "valve.toml").name, "valve_guard")

    def test_init_without_a_limit_is_an_error_and_writes_nothing(self):
        d = workdir()
        argv = [a for i, a in enumerate(self.ARGV) if a != "--limit-ms" and self.ARGV[i - 1] != "--limit-ms"]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = chaoslab_cli.main(argv + ["--out", str(d / "valve.toml")])
            except SystemExit as stop:
                code = stop.code
        self.assertNotEqual(code, 0)
        self.assertIn("--limit-ms", out.getvalue() + err.getvalue())
        self.assertFalse((d / "valve.toml").exists())

    def test_a_refusal_exits_3_and_leaves_no_file(self):
        d = workdir()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = chaoslab_cli.main(self.ARGV[:-1] + ["0", "--out", str(d / "valve.toml")])
        self.assertEqual(code, 3)
        self.assertIn("INFRASTRUCTURE ERROR", out.getvalue())
        self.assertFalse((d / "valve.toml").exists())


if __name__ == "__main__":
    unittest.main()
