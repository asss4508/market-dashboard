import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import recover_hourly as recovery


NOW = datetime(2026, 12, 1, 5, 5, tzinfo=timezone.utc)


class LocalHourlyRecoveryTests(unittest.TestCase):
    def test_active_and_unknown_states_do_not_dispatch(self):
        for status in ("queued", "in_progress", "pending"):
            self.assertEqual(recovery.decision(NOW, lambda _: {"workflow_runs": [{"status": status}]}), "collector_active")
        for raw in ({}, {"workflow_runs": []}, {"workflow_runs": [{"status": "unknown"}]}):
            with self.assertRaises(ValueError):
                recovery.decision(NOW, lambda _: raw)

    def test_macro_only_failure_and_recent_successful_full_attempt(self):
        run = {"workflow_runs": [{"status":"completed", "head_branch":"master", "id":7, "updated_at":NOW.isoformat()}]}
        steps = [{"name":name, "conclusion":"success", "started_at":(NOW-timedelta(minutes=52)).isoformat()}
                 for name in recovery.REQUIRED]
        def read(path):
            return {"jobs":[{"steps":steps}]} if "actions/runs" in path else run
        self.assertEqual(recovery.decision(NOW, read), "all_collectors_checked_within_hour")
        for step in steps:
            step["conclusion"] = "skipped"
            self.assertEqual(recovery.decision(NOW, read), "stale")
            step["conclusion"] = "success"
        steps[0]["started_at"] = (NOW-timedelta(minutes=61)).isoformat()
        self.assertEqual(recovery.decision(NOW, read), "stale")

    def test_recent_local_intent_survives_relaunch_and_crosses_hour_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory)/"state.sqlite3"
            self.assertTrue(recovery.reserve(db, NOW))
            self.assertFalse(recovery.reserve(db, NOW+timedelta(minutes=58)))
            self.assertTrue(recovery.reserve(db, NOW+timedelta(minutes=60)))
