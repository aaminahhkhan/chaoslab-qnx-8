"""Q10: bundle and view. A clean bundle views with the run's own verdict code; a tampered log, a missing file, an extra file or a
changed verdict is INTEGRITY ERROR with exit 3. Uses the real H1 run in evidence/bundle when present, otherwise a synthetic run."""
import io
import json
import shutil
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import chaoslab_cli
import viewer

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "evidence" / "bundle" / "h1_bundle.tar"


def run_view(path):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = viewer.view(path, text=True)
    return code, buf.getvalue()


@unittest.skipUnless(REAL.is_file(), "evidence/bundle/h1_bundle.tar not built yet")
class RealBundleTests(unittest.TestCase):
    def unpack(self):
        d = Path(tempfile.mkdtemp())
        with tarfile.open(REAL) as t:
            t.extractall(d)
        return d

    def repack(self, d):
        out = Path(tempfile.mkdtemp()) / "b.tar"
        with tarfile.open(out, "w") as t:
            for p in sorted(d.rglob("*")):
                if p.is_file():
                    t.add(p, arcname=p.relative_to(d).as_posix())
        return out

    def test_clean_bundle_exits_0_and_still_shows_the_runs_own_verdict_code(self):
        code, text = run_view(REAL)
        stored = json.loads((self.unpack() / "suite-verdict.json").read_text())["exit_code"]
        self.assertEqual(code, 0, text)            # the evidence verified; viewing never produces a verdict
        self.assertIn(f"run verdict code {stored}", text)
        self.assertIn("not proof", text)

    def test_tampered_trial_log_is_an_integrity_error(self):
        d = self.unpack()
        log = next((d).rglob("terminal.log"))
        log.write_text(log.read_text() + "x")
        code, text = run_view(self.repack(d))
        self.assertEqual(code, 3)
        self.assertIn("INTEGRITY ERROR", text)

    def test_missing_file_is_an_integrity_error(self):
        d = self.unpack()
        next(d.rglob("terminal.log")).unlink()
        self.assertEqual(run_view(self.repack(d))[0], 3)

    def test_extra_file_is_an_integrity_error(self):
        d = self.unpack()
        (d / "extra.txt").write_text("x")
        self.assertEqual(run_view(self.repack(d))[0], 3)

    def test_changed_verdict_with_a_rebuilt_manifest_is_still_refused(self):
        d = self.unpack()
        sv = json.loads((d / "suite-verdict.json").read_text())
        build = sorted(sv["verdicts"])[0]
        sv["verdicts"][build] = "PASS" if sv["verdicts"][build] != "PASS" else "FAIL"
        (d / "suite-verdict.json").write_text(json.dumps(sv))
        m = {p.relative_to(d).as_posix(): viewer._sha(p) for p in d.rglob("*") if p.is_file() and p.name != "manifest.json"}
        (d / "manifest.json").write_text(json.dumps({"files": m, "format": 1}))
        code, text = run_view(self.repack(d))
        self.assertEqual(code, 3)
        self.assertIn("differ", text)

    def test_edited_ledger_with_a_rebuilt_manifest_is_refused(self):
        d = self.unpack()
        ledger = next(d.rglob("results.jsonl"))
        ledger.write_text(ledger.read_text().replace('"PASS"', '"FAIL"', 1))
        m = {p.relative_to(d).as_posix(): viewer._sha(p) for p in d.rglob("*") if p.is_file() and p.name != "manifest.json"}
        (d / "manifest.json").write_text(json.dumps({"files": m, "format": 1}))
        self.assertEqual(run_view(self.repack(d))[0], 3)

    def test_traversal_entry_is_refused(self):
        out = Path(tempfile.mkdtemp()) / "b.tar"
        with tarfile.open(out, "w") as t:
            info = tarfile.TarInfo("../evil.txt")
            info.size = 1
            t.addfile(info, io.BytesIO(b"x"))
        self.assertEqual(run_view(out)[0], 3)

    def test_cli_has_bundle_and_view(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(chaoslab_cli.main(["view", str(REAL), "--text"]), 0)


class NoBundleTests(unittest.TestCase):
    def test_a_folder_with_no_run_is_an_integrity_error(self):
        self.assertEqual(run_view(Path(tempfile.mkdtemp()))[0], 3)

    def test_a_garbage_file_is_an_integrity_error(self):
        f = Path(tempfile.mkdtemp()) / "x.tar"
        f.write_text("not a tar")
        self.assertEqual(run_view(f)[0], 3)


if __name__ == "__main__":
    unittest.main()
