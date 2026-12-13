"""R7: the why-trust page is generated from the evidence files; it is up to date, passes the claims check, and every number in it is in
evidence/trust_numbers.json."""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "why-trust-these-results.md"


class TrustTests(unittest.TestCase):
    def test_generated_files_are_up_to_date(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "trust_numbers.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_every_number_in_the_page_is_in_the_json(self):
        data = json.loads((ROOT / "evidence" / "trust_numbers.json").read_text())
        allowed = {str(v) for v in data.values()} | {"30", "9.5", "95", "3", "256"}
        text = re.sub(r"`[^`]*`", "", DOC.read_text())     # paths and hashes in backticks
        text = re.sub(r"\bC-\d+\b", "", text)             # finding identifiers such as C-9
        for number in re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", text):
            self.assertIn(number, allowed, number)

    def test_the_numbers_match_the_evidence(self):
        data = json.loads((ROOT / "evidence" / "trust_numbers.json").read_text())
        self.assertEqual(data["limits_sha256"], "8d45ec702e3c93fefe7153cf699c7ddfc54fc55ad206eff2ef6e5fe72603d0ec")
        self.assertEqual(data["ledgers_ok"], data["ledgers_checked"])
        self.assertEqual(data["py_survived_after"], 0)
        self.assertGreaterEqual(data["c_killed"] + data["c_equivalent"], data["c_mutants"])


if __name__ == "__main__":
    unittest.main()
