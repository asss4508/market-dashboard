import unittest
from unittest.mock import patch

from collect_etf_capital import basket, benchmark, collect_fund, estimates, implied_units, merge_observation, observation


class CapitalTest(unittest.TestCase):
    def test_precision_must_identify_single_outstanding_unit_count(self):
        self.assertEqual(implied_units(12457119897, 6920.622165), 1800000)
        self.assertEqual(implied_units(84394194947, 8745.512429), 9650000)
        self.assertIsNone(implied_units(12457119897, 6921))
        self.assertIsNone(implied_units(10005, 1000.00))

    def test_decomposition_reconciles_entries_exits_and_quantity_changes(self):
        yesterday = observation("2026-12-03", 1_000_000, 1, 10, 100, impliedUnits=100000)
        today = observation("2026-12-04", 1_250_000, 1, 10, 100, impliedUnits=125000)
        old = {"A": {"quantity": 4}, "B": {"quantity": 2}}
        current = {"A": {"quantity": 6, "weightPct": 3, "marketValue": 30},
                   "C": {"quantity": 3, "weightPct": 1.5, "marketValue": 15}}
        rows = estimates(today, yesterday, current, old)
        self.assertEqual(rows["A"]["quantityDelta"], 3500)
        self.assertEqual((rows["A"]["allocationValueKrw"], rows["A"]["creationValueKrw"]), (10000, 7500))
        self.assertEqual(rows["A"]["estimatedValueKrw"], 37500)
        self.assertEqual(rows["B"]["quantityDelta"], -2000)
        self.assertIsNone(rows["B"]["allocationValueKrw"])
        self.assertEqual(rows["C"]["allocationQuantityDelta"], 3000)
        self.assertIsNone(estimates(today, yesterday, current, None)["C"]["quantityDelta"])
        self.assertIsNone(estimates(today, {**yesterday, "cuSize": 50}, current, old)["A"]["quantityDelta"])
        self.assertIsNone(estimates({**today, "cuSize": None}, yesterday, current, old)["A"]["estimatedQuantity"])
        self.assertIsNone(estimates({**today, "navKrw": 1}, yesterday, current, old)["A"]["quantityDelta"])

    def test_merge_keeps_same_date_verified_fields_and_invalidates_revised_estimates(self):
        old = observation("2026-12-04", 1505000, 1, 15.05, 100, impliedUnits=100000, listedUnits=100000)
        coarse = observation("2026-12-04", 2000000, 1_000_000, None, None)
        self.assertEqual(merge_observation(old, coarse), old)
        corrected = observation("2026-12-04", 1600000, 1, 16.12, 100)
        merged = merge_observation(old, corrected)
        self.assertEqual(merged["listedUnits"], 100000)
        self.assertIsNone(merged["impliedUnits"])

    def test_basket_uses_stock_intelligence_identity(self):
        snap = {"date": "2026-12-04", "complete": True, "holdings": [{"code": "US67066G1040", "assetType": "security"}]}
        self.assertEqual(list(basket({"latest": snap}, snap["date"])), ["NVDA US EQUITY"])

    def test_benchmark_requires_exact_calendar_pair(self):
        sessions = ["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
        data = {sessions[0]: (100, 1000), sessions[-1]: (102, 990)}
        self.assertEqual(benchmark("공시 지수", data, sessions[-1], sessions)["excessPct"], 3)
        self.assertIsNone(benchmark("공시 지수", {sessions[-1]: (100, 1200)}, sessions[-1], sessions))

    def test_out_of_scope_source_response_cannot_replace_last_verified_session(self):
        stored = observation("2026-12-03", 10000, 1, 100, 100)
        future = observation("2026-12-07", 20000, 1, 100, 100)
        fund = {"ticker": "000001", "brand": "TEST", "sourceUrl": "https://issuer.test/"}
        with patch.dict("collect_etf_capital.READERS", {"TEST": lambda *_: ({future["date"]: future}, None, {})}):
            got = collect_fund(fund, {"history": [stored]}, ["2026-12-03", "2026-12-04"], "2026-12-05")
        self.assertEqual(got["status"], "cached")
        self.assertEqual(got["history"], [stored])
        self.assertEqual(got["asOf"], "2026-12-03")
