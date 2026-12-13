"""R12: the freeze checker on synthetic diffs."""
import unittest

import freeze_check as fc


class FreezeTests(unittest.TestCase):
    def test_code_change_fails(self):
        self.assertEqual(fc.violations(["M\thost/rules.py"]), ["host/rules.py"])

    def test_docs_and_evidence_pass(self):
        self.assertEqual(fc.violations(["M\tdocs/a.md", "A\tevidence/x/y.txt", "M\tREADME.md", "M\tLICENSE", "A\t.github/workflows/ci.yml"]), [])

    def test_rename_into_code_fails(self):
        self.assertEqual(fc.violations(["R100\tdocs/a.py\thost/a.py"]), ["host/a.py"])

    def test_rename_out_of_code_fails(self):
        self.assertEqual(fc.violations(["R100\thost/a.py\tdocs/a.py"]), ["host/a.py"])

    def test_deleting_a_test_fails(self):
        self.assertEqual(fc.violations(["D\thost/tests/test_x.py"]), ["host/tests/test_x.py"])

    def test_spec_and_scripts_are_not_allowed(self):
        self.assertEqual(sorted(fc.violations(["M\tspec/limits.toml", "M\tscripts/build.sh"])), ["scripts/build.sh", "spec/limits.toml"])

    def test_lookalike_prefix_fails(self):
        self.assertEqual(fc.violations(["M\tdocsx/a.md", "M\tREADME.md.bak"]), ["docsx/a.md", "README.md.bak"])


if __name__ == "__main__":
    unittest.main()
