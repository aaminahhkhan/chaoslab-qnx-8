"""Q4: infrastructure faults never give a PASS and never corrupt the ledger. Host tests for the ledger writer, the resume
rules and the quarantine of a half-written line. The guest faults (ssh drop, SIGKILL, disk full, reboot) are run for real by
scripts/test_q4_fault.sh and recorded under evidence/robustness/."""
import errno
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

HOST = Path(__file__).resolve().parents[1]
ROOT = HOST.parent
sys.path.insert(0, str(HOST))

import ledger_io  # noqa: E402


def rows(n, build="b"):
    return [dict(scenario_id=i, build=build, fault="kill", load="none", jitter_us=0) for i in range(n)]


def write_ledger(path, rs, tail=b""):
    path.write_bytes(b"".join(json.dumps(r).encode() + b"\n" for r in rs) + tail)


class WriterTests(unittest.TestCase):
    def test_every_row_is_flushed_and_synced_before_the_next(self):
        path = Path(tempfile.mkdtemp()) / "results.jsonl"
        with mock.patch.object(ledger_io.os, "fsync") as fsync, ledger_io.LedgerWriter(path) as w:
            for r in rows(3):
                w.append(r)
        self.assertGreaterEqual(fsync.call_count, 3)
        self.assertEqual([json.loads(l) for l in path.read_text().splitlines()], rows(3))

    def test_creating_over_an_existing_ledger_is_refused(self):
        path = Path(tempfile.mkdtemp()) / "results.jsonl"
        path.write_text("x\n")
        with self.assertRaises(FileExistsError):
            ledger_io.LedgerWriter(path)

    def test_a_full_disk_stops_cleanly_and_leaves_a_whole_prefix(self):
        """A real file-size limit (EFBIG) stands in for a full disk: the writer must raise, never leave half a row, and keep the earlier rows."""
        code = textwrap.dedent(f"""
            import json, resource, signal, sys
            sys.path.insert(0, {str(HOST)!r})
            import ledger_io
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (400, 400))
            path = sys.argv[1]
            written = 0
            try:
                with ledger_io.LedgerWriter(path) as w:
                    for i in range(50):
                        w.append(dict(scenario_id=i, build="b", fault="kill", load="none", jitter_us=0))
                        written += 1
            except ledger_io.LedgerWriteError as error:
                print("RAISED", written, error)
        """)
        path = Path(tempfile.mkdtemp()) / "results.jsonl"
        out = subprocess.run([sys.executable, "-c", code, str(path)], capture_output=True, text=True)
        self.assertIn("RAISED", out.stdout, out.stdout + out.stderr)
        data = path.read_bytes()
        self.assertTrue(data.endswith(b"\n"))
        lines = data.splitlines()
        self.assertEqual(len(lines), int(out.stdout.split()[1]))
        for line in lines:
            json.loads(line)
        self.assertLessEqual(len(data), 400)

    def test_enospc_from_the_file_object_is_reported_as_a_write_error(self):
        path = Path(tempfile.mkdtemp()) / "results.jsonl"
        w = ledger_io.LedgerWriter(path)
        w.append(rows(1)[0])
        with mock.patch.object(ledger_io.os, "write", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaises(ledger_io.LedgerWriteError):
                w.append(rows(2)[1])
        w.close()
        self.assertEqual(len(path.read_text().splitlines()), 1)


class QuarantineTests(unittest.TestCase):
    def test_a_half_written_last_line_is_moved_aside_not_deleted(self):
        d = Path(tempfile.mkdtemp())
        write_ledger(d / "results.jsonl", rows(3), tail=b'{"scenario_id": 3, "bui')
        moved = ledger_io.quarantine_tail(d / "results.jsonl")
        self.assertEqual(moved, len(b'{"scenario_id": 3, "bui'))
        self.assertEqual((d / "results.partial").read_bytes(), b'{"scenario_id": 3, "bui\n')
        self.assertEqual(len((d / "results.jsonl").read_text().splitlines()), 3)
        self.assertTrue((d / "results.jsonl").read_bytes().endswith(b"\n"))

    def test_a_clean_ledger_is_untouched(self):
        d = Path(tempfile.mkdtemp())
        write_ledger(d / "results.jsonl", rows(2))
        before = (d / "results.jsonl").read_bytes()
        self.assertEqual(ledger_io.quarantine_tail(d / "results.jsonl"), 0)
        self.assertEqual((d / "results.jsonl").read_bytes(), before)
        self.assertFalse((d / "results.partial").exists())

    def test_quarantine_appends_and_never_overwrites_an_earlier_partial(self):
        d = Path(tempfile.mkdtemp())
        (d / "results.partial").write_bytes(b"old\n")
        write_ledger(d / "results.jsonl", rows(1), tail=b"{bad")
        ledger_io.quarantine_tail(d / "results.jsonl")
        self.assertEqual((d / "results.partial").read_bytes(), b"old\n{bad\n")

    def test_a_corrupt_complete_line_is_refused_and_nothing_is_changed(self):
        d = Path(tempfile.mkdtemp())
        (d / "results.jsonl").write_bytes(json.dumps(rows(1)[0]).encode() + b"\nnot json\n" + json.dumps(rows(2)[1]).encode() + b"\n")
        before = (d / "results.jsonl").read_bytes()
        with self.assertRaises(ledger_io.LedgerCorrupt):
            ledger_io.quarantine_tail(d / "results.jsonl")
        self.assertEqual((d / "results.jsonl").read_bytes(), before)


GUEST = {"address": "127.0.0.1", "port": 2226, "arch": "x86_64", "expected_vcpus": 2}


def make_run(cases, builds=("b1", "b2"), done=0, sha="r" * 64, seed=7, completed=False, guest=GUEST, limits=None):
    d = Path(tempfile.mkdtemp()) / "run"
    d.mkdir()
    plan = dict(builds=list(builds), seed=seed, cases=cases, attempts_per_case=1, rules_sha256=sha, limits_sha256=limits, guest_config=guest)
    (d / "predeclared.json").write_text(json.dumps(plan))
    order = [(b, i) for b in builds for i in range(len(cases))]
    write_ledger(d / "results.jsonl", [dict(scenario_id=i, build=b, fault="kill", load="none", jitter_us=0) for b, i in order[:done]])
    if completed:
        (d / "completion.json").write_text("{}")
    return d


CASES = [["kill", "none", 0], ["freeze", "none", 0], ["kill", "cpu", 0]]


class ResumePlanTests(unittest.TestCase):
    def plan(self, d, **kw):
        args = dict(rules_sha256="r" * 64, seed=7, cases=CASES, builds=("b1", "b2"), limits_sha256=None, guest_config=GUEST)
        args.update(kw)
        return ledger_io.resume_plan(d, **args)

    def test_resumes_at_the_first_missing_trial(self):
        d = make_run(CASES, done=4)
        plan = self.plan(d)
        self.assertEqual(plan.done, 4)
        self.assertEqual(plan.todo[0], ("b2", 1))
        self.assertEqual(len(plan.todo), 2)

    def test_nothing_done_resumes_at_the_start(self):
        self.assertEqual(self.plan(make_run(CASES, done=0)).todo[0], ("b1", 0))

    def test_every_mismatch_is_refused_with_its_reason(self):
        d = make_run(CASES, done=2)
        for name, kw, word in (("rules", dict(rules_sha256="x" * 64), "rules file"), ("seed", dict(seed=8), "seed"),
                               ("cases", dict(cases=CASES[:2]), "scenarios"), ("builds", dict(builds=("b2", "b1")), "builds"),
                               ("limits", dict(limits_sha256="a" * 64), "limits"),
                               ("guest", dict(guest_config=dict(GUEST, port=2227)), "guest")):
            with self.subTest(name), self.assertRaisesRegex(ledger_io.ResumeRefused, word):
                self.plan(d, **kw)

    def test_a_finished_run_cannot_be_resumed(self):
        with self.assertRaisesRegex(ledger_io.ResumeRefused, "already finished"):
            self.plan(make_run(CASES, done=6, completed=True))

    def test_a_run_from_before_resume_support_is_refused(self):
        d = make_run(CASES, done=2)
        plan = json.loads((d / "predeclared.json").read_text())
        del plan["guest_config"]
        (d / "predeclared.json").write_text(json.dumps(plan))
        with self.assertRaisesRegex(ledger_io.ResumeRefused, "guest"):
            self.plan(d)

    def test_a_ledger_that_is_not_a_prefix_of_the_plan_is_refused(self):
        d = make_run(CASES, done=2)
        rs = [json.loads(l) for l in (d / "results.jsonl").read_text().splitlines()]
        rs[1]["scenario_id"] = 2
        write_ledger(d / "results.jsonl", rs)
        with self.assertRaisesRegex(ledger_io.ResumeRefused, "order"):
            self.plan(d)

    def test_more_rows_than_planned_is_refused(self):
        d = make_run(CASES, done=6)
        with (d / "results.jsonl").open("ab") as f:
            f.write(json.dumps(rows(1)[0]).encode() + b"\n")
        with self.assertRaises(ledger_io.ResumeRefused):
            self.plan(d)

    def test_a_half_written_tail_is_quarantined_before_planning(self):
        d = make_run(CASES, done=2)
        with (d / "results.jsonl").open("ab") as f:
            f.write(b'{"scenario_id": 2, "bu')
        plan = self.plan(d)
        self.assertEqual(plan.done, 2)
        self.assertEqual(plan.quarantined_bytes, len(b'{"scenario_id": 2, "bu'))
        self.assertTrue((d / "results.partial").is_file())

    def test_the_interrupted_trial_folder_is_kept_under_a_new_name(self):
        d = make_run(CASES, done=2)
        (d / "trials" / "b1" / "002").mkdir(parents=True)
        (d / "trials" / "b1" / "002" / "terminal.log").write_text("partial")
        plan = self.plan(d)
        kept = ledger_io.set_aside_interrupted(d, plan)
        self.assertEqual(len(kept), 1)
        self.assertFalse((d / "trials" / "b1" / "002").exists())
        self.assertEqual((kept[0] / "terminal.log").read_text(), "partial")
        self.assertIn("interrupted", kept[0].name)

    def test_set_aside_never_overwrites_an_earlier_interrupted_folder(self):
        d = make_run(CASES, done=2)
        for _ in range(2):
            (d / "trials" / "b1" / "002").mkdir(parents=True)
            kept = ledger_io.set_aside_interrupted(d, self.plan(d))
        self.assertEqual(len(list((d / "trials" / "b1").glob("002.interrupted-*"))), 2)


class CliResumeTests(unittest.TestCase):
    def test_resume_flag_is_passed_to_the_campaign_with_the_run_folder(self):
        import chaoslab_cli
        text = (HOST / "chaoslab_cli.py").read_text()
        self.assertIn("--resume", text)
        self.assertIn('"--resume-run"', text)

    def test_campaign_records_the_guest_config_in_the_plan_and_resumed_counts_in_completion(self):
        text = (HOST / "supervised_campaign.py").read_text()
        for needle in ("guest_config=", "resumed_rows", "interrupted_attempts", "ledger_io"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()


class OrphanTests(unittest.TestCase):
    """A SIGKILLed campaign leaves its guest workload running (found on the real guest: supervisor at priority 60 plus a motor).
    On resume only processes that run from this run's own deployment folder are found, by exact path, never by substring."""
    PIDIN = textwrap.dedent("""\
        157519896 /tmp/supervised_d7__d4u6umh/safety_supervisor /chaoslab-matrix-03320aea7994-3 cdb38f7684078a55
        157556761 /tmp/supervised_d7__d4u6umh/motor_buggy 157519896 1
        158027796 sh -c sh
        200000001 /tmp/supervised_d7__d4u6umh2/motor_buggy 1 1
        200000002 /tmp/supervised_d7__d4u6umh/sub/motor_buggy 1 1
        200000003 /bin/cat /tmp/supervised_d7__d4u6umh/motor_buggy
        200000004 /tmp/other/hog_ms /tmp/supervised_d7__d4u6umh/x
        """)

    def test_finds_only_processes_run_from_the_deployment_folder(self):
        import guest_storage
        found = guest_storage.orphan_pids(self.PIDIN, "/tmp/supervised_d7__d4u6umh")
        self.assertEqual(found, [(157519896, "/tmp/supervised_d7__d4u6umh/safety_supervisor"),
                                 (157556761, "/tmp/supervised_d7__d4u6umh/motor_buggy")])

    def test_nothing_found_in_an_unrelated_folder(self):
        import guest_storage
        self.assertEqual(guest_storage.orphan_pids(self.PIDIN, "/tmp/supervised_d7_zzzzzzzz"), [])

    def test_an_unrecognised_deployment_folder_is_refused(self):
        import guest_storage
        for bad in ("/tmp", "/", "/tmp/anything", "/tmp/supervised_d7_x/../.."):
            with self.assertRaises(ValueError):
                guest_storage.orphan_pids(self.PIDIN, bad)

    def test_resume_clears_the_runs_own_orphans_and_records_them(self):
        text = (HOST / "supervised_campaign.py").read_text()
        for needle in ("orphan_pids", "orphans-killed", "kill -KILL"):
            self.assertIn(needle, text)
