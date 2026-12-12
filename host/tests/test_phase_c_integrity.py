import unittest

from lease_verifier import verify
from guest_storage import check_space, validate_trial_path


def fixture(mode):
    return f"""unarmed_baseline=PASS
lease_fault={mode} fault_before_ns=100000000 fault_after_ns=100001000 observed_ns=110000000 cause=4 owner=42 disconnected_live=1 fault_cycles=123
cleanup_and_untrusted_reset=PASS
explicit_reset_accepted=YES
reset=PASS baseline_after_resume_ns=2000000000 unarmed_after_reset=PASS
SUPERVISOR_READY pid=42 chid=1
fixture_exit=0
"""


class EvidenceTests(unittest.TestCase):
    def test_invalid_baseline_value_is_not_pass(self):
        text = fixture("kill").replace("unarmed_baseline=PASS", "unarmed_baseline=PASS_INVALID")
        self.assertEqual(verify({"kill": text})[0]["verdict"], "INCONCLUSIVE")

    def test_quoted_reset_with_explicit_denial_is_not_pass(self):
        text = fixture("kill").replace("explicit_reset_accepted=YES",
            'diagnostic="explicit_reset_accepted=YES"\nexplicit_reset_accepted=NO')
        self.assertEqual(verify({"kill": text})[0]["verdict"], "INCONCLUSIVE")

    def test_extra_duplicate_conflict_or_diagnostic_rejects_complete_ledger(self):
        for extra in ("explicit_reset_accepted=NO", "fixture_exit=error",
                      "unarmed_baseline=PASS", "diagnostic=unexpected"):
            with self.subTest(extra=extra):
                self.assertEqual(verify({"kill": fixture("kill") + extra + "\n"})[0]["verdict"],
                                 "INCONCLUSIVE")

    def test_empty_reports_all_three_modes_inconclusive(self):
        self.assertEqual([r["verdict"] for r in verify({})], ["INCONCLUSIVE"] * 3)

    def test_rejects_mislabel_missing_reset_and_duplicate(self):
        rows = verify({"kill": fixture("disconnect"),
                       "disconnect": fixture("disconnect").replace("explicit_reset_accepted=YES\n", ""),
                       "expire": fixture("expire") + fixture("expire")})
        self.assertEqual([r["verdict"] for r in rows], ["INCONCLUSIVE"] * 3)

    def test_valid_full_ledger_passes(self):
        self.assertTrue(all(row["verdict"] == "PASS" for row in verify(
            {mode: fixture(mode) for mode in ("kill", "disconnect", "expire")})))

    def test_does_not_hide_observed_deadline_failure(self):
        result = verify({"kill": fixture("kill").replace("observed_ns=110000000",
                                                              "observed_ns=150001001")})
        self.assertEqual(result[0]["verdict"], "FAIL")


class GuestStorageTests(unittest.TestCase):
    def test_free_space_and_unparseable_output_fail_closed(self):
        self.assertEqual(check_space("disk 100000 20000 80000 20% /data\n"), 80000)
        for text in ("disk 10000 9000 1000 90% /data", "not a df record"):
            with self.assertRaises(ValueError):
                check_space(text)

    def test_refuses_path_traversal_or_wrong_scope(self):
        path = "/tmp/chaoslab-matrix-0123456789ab-42"
        self.assertEqual(validate_trial_path(path), path)
        for path in ("/tmp", "/tmp/chaoslab-matrix-0123456789ab-42/../other", "/dev/shmem/x"):
            with self.assertRaises(ValueError):
                validate_trial_path(path)
