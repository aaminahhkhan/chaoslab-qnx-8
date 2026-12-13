"""The README's test command (run from the repository root) must load every test module, whatever order they are found in."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class DiscoveryTests(unittest.TestCase):
    def test_every_test_file_loads_from_the_repository_root(self):
        code = ("import unittest\n"
                "def walk(s):\n"
                "    for t in s:\n"
                "        if isinstance(t, unittest.TestSuite): yield from walk(t)\n"
                "        else: yield t\n"
                "bad = [t.id() for t in walk(unittest.defaultTestLoader.discover('host/tests')) if 'FailedTest' in type(t).__name__]\n"
                "print('\\n'.join(bad))\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.stdout.strip(), "", out.stderr[-500:])

    def test_each_test_file_loads_on_its_own_from_the_root(self):
        for name in ("test_accuracy.py", "test_blind_check.py"):
            out = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "host/tests", "-p", name],
                                 cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr[-500:])


if __name__ == "__main__":
    unittest.main()
