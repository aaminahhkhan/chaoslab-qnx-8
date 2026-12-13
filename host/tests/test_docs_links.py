"""Every repository path named in backticks, and every markdown link, in README and docs/*.md exists."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = [ROOT / "README.md"] + sorted((ROOT / "docs").glob("*.md"))
PREFIXES = ("evidence/", "docs/", "host/", "scripts/", "target/", "targets/", "spec/", ".github/")
NOT_YET = {"docs/contest-rules.txt"}   # the owner pastes this file


class DocLinkTests(unittest.TestCase):
    def test_named_repository_paths_exist(self):
        for doc in DOCS:
            for path in re.findall(r"`([^`\s]+)`", doc.read_text()):
                path = path.rstrip(".,;:").split(":")[0]
                if path.startswith(PREFIXES) and "*" not in path and "<" not in path and path not in NOT_YET:
                    self.assertTrue((ROOT / path.rstrip("/")).exists() or path.startswith("results/"), f"{doc.name}: {path}")

    def test_markdown_links_resolve(self):
        for doc in DOCS:
            for target in re.findall(r"\]\(([^)#]+)\)", doc.read_text()):
                if not target.startswith("http"):
                    self.assertTrue((doc.parent / target).exists(), f"{doc.name}: {target}")


if __name__ == "__main__":
    unittest.main()
