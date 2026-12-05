from datetime import datetime, timedelta, timezone
import unittest

from check_publication import inspect


class PublicationTests(unittest.TestCase):
    def test_stale_release_requires_idle_publisher_and_respects_grace_and_retry(self):
        now = datetime(2026, 12, 4, 7, tzinfo=timezone.utc)
        commit = {"commit": {"tree": {"sha": "t"}, "committer": {"date": (now - timedelta(hours=2)).isoformat()}}}
        runs = []
        def read(path):
            if path.startswith("commits?"):
                return [commit]
            if path == "git/trees/t":
                return {"tree": [{"path": "data", "type": "tree", "sha": "a" * 40}]}
            return {"workflow_runs": runs}
        self.assertEqual(inspect(now, read, lambda _: "a" * 40), "published")
        self.assertEqual(inspect(now, read, lambda _: None), "needs_publication")
        runs.append({"event": "workflow_dispatch", "status": "in_progress"})
        self.assertEqual(inspect(now, read, lambda _: None), "deployment_running")
        runs[0].update(status="completed", created_at=(now - timedelta(minutes=40)).isoformat())
        self.assertEqual(inspect(now, read, lambda _: "old"), "recent_repair_requested")
        commit["commit"]["committer"]["date"] = (now - timedelta(minutes=3)).isoformat()
        self.assertEqual(inspect(now, read, lambda _: None), "within_deployment_window")
