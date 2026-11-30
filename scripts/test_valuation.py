import json
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from data_pipeline import Dashboard, KST
from valuation import collect_screen, screen_medians, update_price_estimates


NOW = datetime(2026, 12, 1, 8, tzinfo=KST)


def screen():
    rows = [
        ["a", "KOSPI", 0, 10, 1], ["b", "KOSPI", 0, None, 2],
        ["c", "KOSPI", 0, 20, 0], ["d", "KOSPI", 1, 1, 1],
        ["e", "KOSDAQ", 0, 40, 3], ["f", "KONEX", 0, 100, 5],
    ]
    return {"schema_version": "1.0", "license": {"id": "aiksd-public-1.1"}, "as_of_iso": "2026-11-27",
            "as_of": "20261127", "generated_kst": "2026-11-30 18:17",
            "fields": ["code", "market", "no_trade_days", "pe_ttm", "pb"], "count": len(rows), "rows": rows}


class ValuationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.dashboard = Dashboard(Path(self.directory.name), NOW)

    def test_different_samples_market_and_real_publication_time(self):
        sample = screen()
        _, published, values = screen_medians(sample, NOW)
        self.assertEqual(values["kospi_pe_ttm_median"], (15, {"sampleCount": 2, "tradedCount": 3}))
        self.assertEqual(values["kospi_pb_median"], (1.5, {"sampleCount": 2, "tradedCount": 3}))
        self.assertEqual(values["kosdaq_pe_ttm_median"][0], 40)
        self.assertEqual(published, "2026-11-30T18:17:00+09:00")
        client = Mock()
        client.get.return_value = json.dumps(sample).encode()
        collect_screen(self.dashboard, client)
        self.dashboard.write()
        reopened = Dashboard(Path(self.directory.name), NOW)
        p = reopened.observations["kospi_pb_median"]["2026-11-27"]
        self.assertEqual((p["availableAt"], p["valuationBasis"]), (published, values["kospi_pb_median"][1]))
        sample["rows"][-1][0] = "a"
        with self.assertRaises(ValueError):
            screen_medians(sample, NOW)

    def test_known_monthly_anchor_and_opposite_price_sensitivity(self):
        d = self.dashboard
        known = "2026-11-04T10:01:00+09:00"
        d.put("kospi_close_monthly", "2026-10-31", 1000, known)
        d.put("kospi_per_monthly", "2026-10-31", 10, known)
        d.put("kospi_dividend_monthly", "2026-10-31", 2, known)
        for day, value in (("2026-10-30", 1000), ("2026-11-03", 1200), ("2026-11-04", 1250)):
            d.put("kospi_ecos", day, value, day + "T16:00:00+09:00")
        update_price_estimates(d)
        per = d.observations["kospi_per_price_estimate"]
        self.assertEqual(list(per), ["2026-11-04"])
        self.assertEqual(per["2026-11-04"]["value"], 12.5)
        self.assertEqual(d.observations["kospi_dividend_price_estimate"]["2026-11-04"]["value"], 1.6)
        self.assertEqual(per["2026-11-04"]["valuationBasis"]["month"], "2026-10-31")
