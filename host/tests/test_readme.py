"""The README tutorial is checked like code: its commands use real subcommands and flags, the files it names exist,
every rules-file snippet is quoted from a real bundled file, and it passes the project's own claims check."""
import re
import subprocess
import unittest
from pathlib import Path

import claims_lint

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()
TITLE = "## Test your own process in ten steps"


def section():
    start = README.index(TITLE)
    rest = README[start + len(TITLE):]
    end = re.search(r"^## ", rest, re.M)
    return TITLE + (rest[:end.start()] if end else rest)


def blocks(text, language):
    return re.findall(rf"```{language}\n(.*?)```", text, re.S)


class TutorialShapeTests(unittest.TestCase):
    def test_section_exists_with_exactly_ten_numbered_steps(self):
        self.assertIn(TITLE, README)
        self.assertEqual(re.findall(r"^### Step (\d+)\b", section(), re.M), [str(n) for n in range(1, 11)])

    def test_it_says_what_the_user_needs_to_know_to_read_a_verdict(self):
        text = section()
        for needle in ("exit code 0", "exit code 1", "exit code 2", "exit code 3", "min_trials", "--cases 30",
                       "not a proof", "adapter level"):
            self.assertIn(needle, text, needle)

    def test_it_passes_the_projects_own_claims_check(self):
        self.assertEqual(claims_lint.lint(section()), [])


class GuestSetupTests(unittest.TestCase):
    def step1(self):
        return re.search(r"### Step 1:.*?(?=### Step 2:)", section(), re.S).group(0)

    def test_step_one_says_where_the_qmp_socket_comes_from(self):
        text = self.step1()
        self.assertNotIn("/path/to/the/dedicated/qmp.sock", text)       # no unexplained placeholder
        self.assertIn("-qmp", text)
        self.assertIn("scripts/launch_phase_a_kvm.sh", text)

    def test_step_one_says_how_to_check_the_guest_is_up(self):
        self.assertIn("uname -a", self.step1())
        self.assertIn("Connection refused", self.step1())


class CommandTests(unittest.TestCase):
    def commands(self):
        out = []
        for block in blocks(section(), "bash"):
            for command in block.replace("\\\n", " ").splitlines():
                if command.strip().startswith("./chaoslab "):
                    out.append(command.strip())
        return out

    def test_the_tutorial_shows_the_whole_workflow(self):
        subs = {c.split()[1] for c in self.commands()}
        self.assertTrue({"run", "report", "counterexample", "replay", "timeline", "live"} <= subs, subs)

    def test_every_subcommand_and_flag_exists(self):
        for command in self.commands():
            tokens = command.split()
            help_text = subprocess.run([str(ROOT / "chaoslab"), tokens[1], "--help"], capture_output=True, text=True,
                                       cwd=ROOT).stdout
            self.assertIn("usage:", help_text, command)
            for flag in [t for t in tokens[2:] if t.startswith("--")]:
                self.assertIn(flag, help_text, f"{flag} in: {command}")

    def test_run_commands_ask_for_at_least_the_minimum_trials(self):
        for command in self.commands():
            if command.split()[1] == "run" and "--evaluate-only" not in command:
                self.assertRegex(command, r"--cases (3\d|[4-9]\d|\d{3,})\b", command)


class FileReferenceTests(unittest.TestCase):
    def test_every_repository_path_the_section_names_exists(self):
        paths = set(re.findall(r"`((?:targets|target|host|scripts|evidence)/[A-Za-z0-9_./-]+)`", section()))
        self.assertTrue(paths)
        for path in sorted(paths):
            self.assertTrue((ROOT / path).exists(), path)

    def test_rules_snippets_are_quoted_from_the_real_bundled_files(self):
        real = "\n".join(p.read_text() for p in [ROOT / "targets" / "navmotor.toml",
                                                  *sorted((ROOT / "targets" / "h1_heater").glob("*.toml"))])
        real_lines = {line.split("#")[0].strip() for line in real.splitlines()}
        snippets = blocks(section(), "toml")
        self.assertTrue(snippets)
        for snippet in snippets:
            for line in snippet.splitlines():
                if line.strip() and not line.strip().startswith("#"):
                    self.assertIn(line.strip(), real_lines, line)


if __name__ == "__main__":
    unittest.main()


class FirstScreenTests(unittest.TestCase):
    """Q11: the first 40 lines show what this is, an image that exists, and a quick-check path of commands that exist."""

    def head(self):
        return "\n".join(README.splitlines()[:40])

    def test_pitch_image_and_limits(self):
        head = self.head()
        self.assertRegex(head, r"(?i)tests? .*safe[- ]state|safe[- ]state .*deadline")
        images = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", head)
        self.assertTrue(images, "no image in the first screen")
        for image in images:
            self.assertTrue((ROOT / image).is_file(), image)
        for needle in ("simulated", "not a certified", "QEMU"):
            self.assertIn(needle, head, needle)

    def test_quick_check_commands_exist(self):
        head = self.head()
        self.assertIn("Quick check", head)
        commands = re.findall(r"^\s*(\./chaoslab view [^\n]+)$", head, re.M)
        self.assertTrue(commands, "no ./chaoslab view command in the quick-check path")
        for command in commands:
            for part in command.split()[2:]:
                if not part.startswith("--"):
                    self.assertTrue((ROOT / part).exists(), part)
        for link in re.findall(r"\]\((docs/[^)]+)\)", head):
            self.assertTrue((ROOT / link).exists(), link)

    def test_legacy_tools_come_after_the_tutorial(self):
        self.assertNotIn("## Run the original crash comparison", README)        # the old phase tools live in their own document
        self.assertLess(README.index("## Test your own process in ten steps"), README.index("docs/legacy_tools.md"))
        self.assertLess(len(README.splitlines()), 250)   # was 220 before the long paragraphs were split into bullets and a results table was added

    def test_step_one_does_not_claim_a_fixed_address_requirement(self):
        self.assertNotIn("refuses to start on anything else", README)
