import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

from data_pipeline import CollectionError, Dashboard, KST, TREASURY
from treasury_yields import supplement_yields


def feed(*rows):
    entries = []
    for day, two, ten in rows:
        fields = []
        for key, value in [("BC_2YEAR", two), ("BC_10YEAR", ten)]:
            fields.append(f'<d:{key} m:null="true"/>' if value is None else
                          f'<d:{key} m:type="Edm.Double">{value}</d:{key}>')
        entries.append(f'<entry><content><m:properties><d:NEW_DATE>{day}T00:00:00</d:NEW_DATE>'
                       + ''.join(fields) + '</m:properties></content></entry>')
    return ('<feed xmlns="http://www.w3.org/2005/Atom" '
            'xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata" '
            'xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices">'
            '<title>DailyTreasuryYieldCurveRateData</title>' + ''.join(entries) + '</feed>').encode()


class TreasuryYieldsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.dashboard = Dashboard(self.directory, datetime(2026, 12, 4, 18, tzinfo=KST))
        self.client = Mock()

    def fail_fred(self):
        for key in ["us2y", "us10y"]:
            self.dashboard.failure(key, CollectionError("timeout", "FRED 접속 시간 초과"))

    def test_latest_only_independent_delivery_survives_reload_and_verified_primary_revisions(self):
        self.dashboard.success("us2y", [("2026-12-01", 4.84)])
        self.fail_fred()
        self.client.get.return_value = feed(("2026-12-01", 4.11, None),
                                            ("2026-12-02", 4.86, 5.07),
                                            ("2026-12-03", 4.86, 5.08))
        supplement_yields(self.dashboard, self.client)
        self.assertFalse(self.dashboard.failed_keys)
        self.client.get.assert_called_once()
        series = self.dashboard.write()["series"]
        self.assertEqual([p["date"] for p in series["us10y"]["points"]], ["2026-12-03"])
        self.assertEqual(series["us2y"]["points"][0]["value"], 4.84)
        self.assertEqual(series["us2y"]["latestDeliverySource"]["url"], TREASURY.url)
        self.assertIn("DGS2", series["us2y"]["source"]["url"])
        next_run = Dashboard(self.directory, datetime(2026, 12, 5, 18, tzinfo=KST))
        next_run.success("us2y", [("2026-12-03", 4.86)])
        next_run.success("us10y", [("2026-12-03", 5.09)])
        supplement_yields(next_run, self.client)
        updated = next_run.write()["series"]
        self.assertEqual(updated["us2y"]["points"], series["us2y"]["points"])
        self.assertEqual(updated["us10y"]["points"][-1]["value"], 5.09)
        self.assertIn("DGS10", updated["us10y"]["latestDeliverySource"]["url"])

    def test_primary_down_same_day_requires_exact_agreement(self):
        self.dashboard.success("us2y", [("2026-12-03", 4.86)])
        self.dashboard.success("us10y", [("2026-12-03", 5.08)])
        self.fail_fred()
        self.client.get.return_value = feed(("2026-12-03", 4.84, 5.08))
        supplement_yields(self.dashboard, self.client)
        self.assertEqual(self.dashboard.failed_keys, {"us2y"})
        self.assertEqual(self.dashboard.diagnostics["us2y"]["code"], "source_conflict")
        self.assertEqual(self.dashboard.observations["us2y"]["2026-12-03"]["value"], 4.86)

    def test_month_boundary_holiday_uses_dated_observation(self):
        self.fail_fred()
        self.client.get.side_effect = [feed(), feed(("2026-11-30", 4.74, 4.93))]
        supplement_yields(self.dashboard, self.client)
        series = self.dashboard.write()["series"]
        self.assertEqual(series["us10y"]["asOf"], "2026-11-30")
        self.assertEqual([call.args[2]["field_tdr_date_value_month"] for call in self.client.get.call_args_list],
                         ["202612", "202611"])

    def test_failed_stale_or_malformed_routes_preserve_points_and_diagnostics(self):
        cases = [
            ([feed(), feed(("2026-11-20", 4.7, 5.0))], "no_recent_observation"),
            ([feed(), feed()], "no_recent_observation"),
            ([feed(("2026-12-02", 4.7, 5.0))], "older_observation"),
            ([feed(("2026-12-05", 4.9, 5.1))], "invalid_date"),
            ([feed(("2026-12-03", 4.7, 5.0), ("2026-12-03", 4.8, 5.1))], "ambiguous_rows"),
            ([feed(("2026-12-03", "NaN", "n/a"))], "invalid_value"),
            ([b"<html/>"], "unexpected_series"), ([b"broken"], "invalid_response"),
            ([CollectionError("http_error", "HTTP 503")], "http_error"),
        ]
        for responses, code in cases:
            with self.subTest(code=code):
                self.dashboard.success("us2y", [("2026-12-03", 4.86)])
                points = self.dashboard.write()["series"]["us2y"]["points"]
                self.fail_fred()
                self.client.get.side_effect = responses
                supplement_yields(self.dashboard, self.client)
                series = self.dashboard.write()["series"]["us2y"]
                self.assertEqual(series["points"], points)
                self.assertEqual(series["status"], "delayed")
                self.assertEqual(self.dashboard.diagnostics["us2y"]["code"], code)
                self.assertIn("timeout", series["error"])
