from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import schedule_audit


class ScheduleAuditStatus(unittest.TestCase):
    def test_unattributed_capture_has_inconclusive_exit(self):
        with tempfile.TemporaryDirectory() as path:
            (Path(path) / "results.jsonl").write_text('{"trial":"000","sampler_errors":[]}\n')
            with patch("sys.argv", ["schedule_audit", path]), \
                    patch.object(schedule_audit, "inspect_trial", return_value=False):
                self.assertEqual(schedule_audit.main(), 2)
