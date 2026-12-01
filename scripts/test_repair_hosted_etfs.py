import copy
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from repair_hosted_etfs import approved_paths, improvement, needs_repair, read_summary, ROOT, windows


class LocalRepairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.public = read_summary(ROOT)

    def test_attempt_timestamp_alone_does_not_trigger_push(self):
        new = copy.deepcopy(self.public)
        new["etf-returns"]["collectedAt"] = "2026-12-01T15:01:00+09:00"
        self.assertFalse(improvement(self.public, new, ["data/etf-returns.json"]))

    def test_later_basket_cannot_hide_another_funds_older_nav(self):
        new = copy.deepcopy(self.public)
        first = next(row for row in new["etf-changes"]["etfs"] if row["latest"])
        first["latest"]["date"] = "2099-01-02"
        ticker = next(iter(new["etf-returns"]["funds"]))
        for period in windows(new["etf-returns"]).values():
            period["funds"][ticker]["asOf"] = None
        with self.assertRaisesRegex(ValueError, "NAV"):
            improvement(self.public, new, [])

    def test_closed_session_coverage_and_publication_alert(self):
        current = date(2026, 12, 1)
        earlier = "2026-11-30"
        basket = {"latest": {"date": earlier}, "status": "current"}
        public = {"etf-changes": {"etfs": [basket], "errors": []},
                  "etf-returns": {"asOf": earlier, "coverage": 1, "funds": {"123450": {"error": None}}}}
        self.assertTrue(needs_repair(public, earlier, current))
        # Exchange-closed weekday with the previous disclosure already collected.
        self.assertFalse(needs_repair(public, earlier, date(2026, 12, 25)))
        basket["latest"]["date"] = current.isoformat()
        self.assertFalse(needs_repair(public, earlier, current))
        public["etf-changes"]["errors"].append({"code": "http_403"})
        self.assertTrue(needs_repair(public, earlier, current))

    def test_public_allowlist_excludes_unrelated_and_malformed_files(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "data").mkdir()
            path = "data/etf-history/0204S0/2026-12-01/latest.json"
            (root / path).parent.mkdir(parents=True)
            (root / path).write_text("{}")
            with self.assertRaisesRegex(ValueError, "Invalid basket"):
                approved_paths(root, [path], {"0204S0"})
            other = "data/local-credentials.json"
            (root / other).write_text("{}")
            with self.assertRaisesRegex(ValueError, "Non-public"):
                approved_paths(root, [other], {"0204S0"})


if __name__ == "__main__":
    unittest.main()
