"""C-9: chaoslab_watch must not parse a number with atol/atoi (no error detection); the pid goes through a checked parser.
The behaviour itself is tested on the real guest by scripts/test_q2_watch_args.sh (evidence/red/c9_watch_args_red.txt)."""
import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "target" / "chaoslab_watch.c"


class WatchParseTests(unittest.TestCase):
    def code(self):
        text = re.sub(r"/\*.*?\*/", "", SRC.read_text(), flags=re.S)
        return re.sub(r"//[^\n]*", "", text)

    def test_no_unchecked_number_parsing(self):
        self.assertEqual(re.findall(r"\b(?:atol|atoi|atoll|atof)\s*\(", self.code()), [])

    def test_pid_is_range_checked(self):
        code = self.code()
        self.assertIn("strtol", code)
        self.assertRegex(code, r"value\s*<\s*2")
        self.assertRegex(code, r"value\s*>\s*INT_MAX")


if __name__ == "__main__":
    unittest.main()
