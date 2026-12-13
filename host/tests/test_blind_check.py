"""R5: the blind target's rules file loads through the strict loader; the seal check, allow-list and comparison behave, and the
comparison refuses to run if the sealed file was opened before the verdict was recorded."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # importable when run from the repository root too

import blind_check as bc
import rules

ROOT = Path(__file__).resolve().parents[2]


def evidence(recorded, opened, verdicts):
    d = Path(tempfile.mkdtemp())
    (d / "verdict_recorded.txt").write_text(recorded)
    if opened is not None:
        (d / "opened_at.txt").write_text(opened)
    import json
    (d / "verdict.json").write_text(json.dumps({"verdicts": verdicts}))
    return d


class BlindTests(unittest.TestCase):
    def test_rules_file_loads_through_the_strict_loader(self):
        loaded = rules.load(ROOT / "targets" / "blind" / "blind.toml")
        target = loaded[0] if isinstance(loaded, tuple) else loaded
        self.assertEqual(target.name, "blind_ctl")
        self.assertEqual(sorted(target.roles), ["build_x", "build_y"])
        self.assertEqual(set(target.roles.values()), {"candidate"})    # neither build is labelled defective
        self.assertGreaterEqual(target.campaign["min_trials"], 30)

    def test_seal_hash_matches_only_the_same_bytes(self):
        d = Path(tempfile.mkdtemp())
        (d / "bug.md").write_text("x")
        (d / "SEAL").write_text(bc.sha256(d / "bug.md") + "  bug.md\n")
        self.assertTrue(bc.seal_matches(d / "SEAL", d / "bug.md"))
        (d / "bug.md").write_text("y")
        self.assertFalse(bc.seal_matches(d / "SEAL", d / "bug.md"))

    def test_committed_seal_has_the_announced_hash(self):
        self.assertEqual((ROOT / "targets" / "blind" / "SEAL.sha256").read_text().split()[0],
                         "9e4a4b6e6e41b82a5bf450190b1544fd190a28db191b8e8ee6e1a4c3162db518")

    def test_allowlist(self):
        self.assertEqual(bc.allowlist_violations(["A\ttargets/blind/blind.toml", "A\tevidence/blind/verdict.json"]), [])
        self.assertEqual(bc.allowlist_violations(["M\thost/rules.py"]), ["host/rules.py"])
        self.assertEqual(bc.allowlist_violations(["R100\ttargets/blind/a\thost/a"]), ["host/a"])
        self.assertEqual(bc.allowlist_violations(["M\ttargets/blindx/a"]), ["targets/blindx/a"])

    def test_outcomes(self):
        self.assertEqual(bc.outcome({"build_x": "FAIL", "build_y": "PASS"}, "build_x"), "hit")
        self.assertEqual(bc.outcome({"build_x": "FAIL", "build_y": "INCONCLUSIVE"}, "build_x"), "hit")
        self.assertEqual(bc.outcome({"build_x": "PASS", "build_y": "PASS"}, "build_x"), "miss")
        self.assertEqual(bc.outcome({"build_x": "INCONCLUSIVE", "build_y": "PASS"}, "build_x"), "miss")
        self.assertEqual(bc.outcome({"build_x": "FAIL", "build_y": "FAIL"}, "build_x"), "false alarm")
        self.assertEqual(bc.outcome({"build_x": "PASS", "build_y": "FAIL"}, "build_x"), "miss and false alarm")

    def test_compare_refuses_if_opened_before_the_verdict(self):
        v = {"build_x": "FAIL", "build_y": "PASS"}
        with self.assertRaises(ValueError):
            bc.compare(evidence("2026-12-13T12:00:00Z", "2026-12-13T11:00:00Z", v), "defective=build_x")
        with self.assertRaises(ValueError):
            bc.compare(evidence("2026-12-13T12:00:00Z", None, v), "defective=build_x")

    def test_compare_after_the_verdict(self):
        v = {"build_x": "FAIL", "build_y": "PASS"}
        self.assertEqual(bc.compare(evidence("2026-12-13T11:00:00Z", "2026-12-13T12:00:00Z", v), "defective=build_x"), "hit")
        self.assertEqual(bc.compare(evidence("2026-12-13T11:00:00Z", "2026-12-13T12:00:00Z", v), "defective=build_y"), "miss and false alarm")

    def test_malformed_key_is_refused(self):
        v = {"build_x": "FAIL", "build_y": "PASS"}
        with self.assertRaises(ValueError):
            bc.compare(evidence("2026-12-13T11:00:00Z", "2026-12-13T12:00:00Z", v), "build_x is bad")


if __name__ == "__main__":
    unittest.main()
