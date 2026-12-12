"""The /dev/chaoslab status and metrics text must be parsed strictly and audited fail-closed."""
import unittest

import chaoslab_control as cc


def metrics_text(accepted=3, malformed=2, unauthorized=1, rate=0, full=0, runs=None, handler=10, extra=()):
    runs = runs if runs is not None else [(i + 1, "dump", "DONE", 0) for i in range(accepted)]
    lines = [f"accepted={accepted}", f"rejected_malformed={malformed}", f"rejected_unauthorized={unauthorized}",
             f"rejected_rate_limited={rate}", f"rejected_queue_full={full}", f"handler_priority={handler}",
             "history_dropped=0", *extra]
    lines += [f"run id={i} cmd={c} state={s} rc={rc}" for i, c, s, rc in runs]
    return "\n".join(lines) + "\n"


SENT = dict(valid=3, malformed=2, unauthorized=1)


class ParseTests(unittest.TestCase):
    def test_parses_keys_and_runs(self):
        parsed = cc.parse_control(metrics_text())
        self.assertEqual(parsed["kv"]["accepted"], "3")
        self.assertEqual(len(parsed["runs"]), 3)
        self.assertEqual(parsed["runs"][0], {"id": 1, "cmd": "dump", "state": "DONE", "rc": 0})

    def test_rejects_duplicate_keys(self):
        with self.assertRaises(ValueError):
            cc.parse_control(metrics_text(extra=["accepted=9"]))

    def test_rejects_malformed_and_quoted_lines(self):
        for bad in ('"accepted=3"', "accepted = 3", "# accepted=3", "accepted=3 extra", "run id=1 cmd=dump"):
            with self.assertRaises(ValueError, msg=bad):
                cc.parse_control(metrics_text(extra=[bad]))

    def test_run_line_values_are_exact(self):
        with self.assertRaises(ValueError):
            cc.parse_control(metrics_text(runs=[(1, "dump", "DONE", 0), (1, "dump", "DONE", 0)]))   # duplicate id
        with self.assertRaises(ValueError):
            cc.parse_control(metrics_text(runs=[(1, "dump", "MAYBE", 0)]))


class AuditTests(unittest.TestCase):
    def audit(self, text, sent=SENT, **kw):
        return cc.audit_control(cc.parse_control(text), sent, **kw)

    def test_balanced_counters_pass(self):
        self.assertEqual(self.audit(metrics_text())["verdict"], "PASS")

    def test_every_attempt_is_accounted_for(self):
        self.assertEqual(self.audit(metrics_text(), dict(valid=4, malformed=2, unauthorized=1))["verdict"], "FAIL")
        self.assertEqual(self.audit(metrics_text(), dict(valid=3, malformed=3, unauthorized=1))["verdict"], "FAIL")

    def test_rate_limited_and_queue_full_count_as_valid_attempts(self):
        text = metrics_text(accepted=2, rate=1, runs=[(1, "dump", "DONE", 0), (2, "dump", "DONE", 0)])
        self.assertEqual(self.audit(text)["verdict"], "PASS")

    def test_unauthorized_sender_must_enqueue_nothing(self):
        text = metrics_text(accepted=4, unauthorized=1)          # accepted includes the denied write
        self.assertEqual(self.audit(text, dict(valid=3, malformed=2, unauthorized=1))["verdict"], "FAIL")

    def test_every_accepted_trigger_has_a_run_id_and_final_outcome(self):
        pending = metrics_text(runs=[(1, "dump", "DONE", 0), (2, "dump", "RUNNING", 0), (3, "dump", "DONE", 0)])
        self.assertEqual(self.audit(pending)["verdict"], "INCONCLUSIVE")
        missing = metrics_text(runs=[(1, "dump", "DONE", 0), (2, "dump", "DONE", 0)])
        self.assertEqual(self.audit(missing)["verdict"], "FAIL")

    def test_failed_execution_is_reported_not_hidden(self):
        text = metrics_text(runs=[(1, "dump", "DONE", 0), (2, "dump", "FAILED", 3), (3, "dump", "DONE", 0)])
        result = self.audit(text)
        self.assertEqual(result["verdict"], "PASS")                 # accepted and executed to a recorded outcome
        self.assertEqual(result["failed_runs"], [2])

    def test_run_ids_must_be_consecutive_from_one(self):
        text = metrics_text(runs=[(1, "dump", "DONE", 0), (3, "dump", "DONE", 0), (4, "dump", "DONE", 0)])
        self.assertEqual(self.audit(text)["verdict"], "FAIL")

    def test_handler_must_stay_at_tier_four(self):
        self.assertEqual(self.audit(metrics_text(handler=60))["verdict"], "FAIL")
        self.assertEqual(self.audit(metrics_text(handler=10))["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main()
