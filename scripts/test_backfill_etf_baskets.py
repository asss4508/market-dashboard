import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backfill_etf_baskets import ds_dated, preferred_sessions, validated_archive
from collect_etf import holding, snapshot
import etf_hanaro


class BasketsTest(unittest.TestCase):
    def test_month_baseline_session_and_prior_session_are_first_pass(self):
        start = date(2026, 10, 20)
        days = [start + timedelta(days=i) for i in range(40) if (start + timedelta(days=i)).weekday() < 5]
        end = date(2026, 11, 27)
        result = preferred_sessions(days, end)
        self.assertEqual([d.isoformat() for d in result[:5]],
                         ["2026-11-27", "2026-11-26", "2026-11-20", "2026-10-27", "2026-10-26"])
        self.assertEqual(sorted(result), [d for d in days if result[4] <= d <= end])
        self.assertEqual(len(preferred_sessions(days, end, 3)), 3)

    def test_ds_uses_issuer_observation_date(self):
        class Saved:
            def get(self, *args):
                return json.dumps({"date": "2026-11-19", "items": [{"ticker": "x"}]})
        self.assertIsNone(ds_dated(Saved(), "ds", date(2026, 11, 20), "now"))

    def test_hanaro_monday_with_explicit_zero_row_sunday(self):
        class Saved:
            def get(self, fund, target, url, params=None):
                if params is None:
                    return b'<input id="pdfDate" value="2026.11.27">'
                if target.weekday() == 6:
                    return b'<input name="totalFundHoldingsListSize" value="0">'
                return (b'<input name="totalFundHoldingsListSize" value="1"><table><tr>'
                        b'<td>1</td><td>012345</td><td>sample</td><td>10</td><td>100</td>'
                        b'<td>100</td></tr></table>')
        monday = date(2026, 11, 23)
        self.assertEqual(etf_hanaro.collect(Saved(), monday, "now", holding, snapshot)["date"], monday.isoformat())
        self.assertIsNone(etf_hanaro.collect(Saved(), monday - timedelta(days=1), "now", holding, snapshot))

    def test_skip_only_matching_snapshot(self):
        d = date(2026, 11, 27)
        with TemporaryDirectory() as folder:
            p = Path(folder, "latest.json")
            self.assertFalse(validated_archive(p, d))
            data = snapshot(d, [holding("123456", "sample", 10, 10, 100)], 1, "now")
            p.write_text(json.dumps(data), encoding="utf-8")
            self.assertTrue(validated_archive(p, d))
            self.assertFalse(validated_archive(p, date(2026, 11, 26)))
            data["holdings"][0]["quantity"] += 1
            p.write_text(json.dumps(data), encoding="utf-8")
            self.assertFalse(validated_archive(p, d))
