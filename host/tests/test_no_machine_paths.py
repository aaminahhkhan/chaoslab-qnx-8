"""Nothing the repository ships may name a path or user of one machine: a fresh clone must work anywhere."""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = ("host", "scripts", "target", "targets", "spec", "hardware", ".github", "chaoslab", "README.md", "docs")
SKIP = ("host/tests/",)           # tests may quote sample paths as data


def shipped_files():
    if (ROOT / ".git").exists():
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True).stdout.decode()
        names = [n for n in out.split("\0") if n]
    else:
        names = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file()]
    return [n for n in names if n.split("/")[0] in SHIPPED and not n.startswith(SKIP) and "__pycache__" not in n]


class MachinePathTests(unittest.TestCase):
    def test_no_home_folder_of_one_user_in_shipped_files(self):
        hits = []
        for name in shipped_files():
            try:
                text = (ROOT / name).read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            hits += [f"{name}:{n}" for n, line in enumerate(text.splitlines(), 1) if "/home/amina" in line or "C:\\Users\\" in line]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
