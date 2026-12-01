import unittest
from datetime import date

from build_etf_overlap import basket, build, issuer_session, prior_month, security_key


DAYS = ["2026-10-27", "2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30"]


def fund(ticker, issuer, strategy="액티브"):
    return {"ticker": ticker, "issuer": issuer, "strategy": strategy}


def row(q, w=1):
    return {"code": "005930", "name": "삼성전자", "assetType": "security", "quantity": q, "weightPct": w}


class OverlapTest(unittest.TestCase):
    def test_intraday_requires_two_issuers_and_immediately_adjacent_baskets(self):
        pair = {"strategy": "액티브", "latest": {"complete": True, "date": "2026-12-01"},
                "previous": {"complete": True, "date": "2026-11-30"}}
        rows = [dict(pair, issuer="A"), dict(pair, issuer="B")]
        self.assertEqual(issuer_session(rows, "2026-11-30", "2026-12-01"), "2026-12-01")
        for series, close, publication in [
            ([rows[0], rows[0]], "2026-11-30", "2026-12-01"),
            (rows, "2026-11-30", "2026-11-30"),
            (rows, "2026-11-27", "2026-12-01"),
        ]:
            self.assertIsNone(issuer_session(series, close, publication))

    def setUp(self):
        self.funds = [fund("111110", "A"), fund("111120", "A"), fund("222220", "B"),
                      fund("333330", "C"), fund("444440", "P", "패시브")]
        self.records = {}

    def put(self, ticker, day, items):
        snap = {"date": day, "complete": True, "totalRows": len(items), "holdings": items}
        self.records[ticker, day] = basket(snap, day)

    def build(self, days=DAYS):
        return build(self.funds, days, lambda t, d: self.records.get((t, d)))

    def test_distinct_issuers_round_trip_and_differing_event_dates(self):
        for i, day in enumerate(DAYS[1:7]):
            self.put("111110", day, [row([10, 15, 10, 10, 10, 10][i], i+.75)])
            self.put("111120", day, [row(0 if i < 4 else 1, 2)])
            self.put("222220", day, [row(5 if i < 5 else 3, 4)])
            self.put("444440", day, [row(i+1, 7)])
        # A later date and multiple funds, but just one independent active manager.
        self.put("111110", DAYS[-1], [row(15)])
        self.put("111120", DAYS[-1], [row(5)])
        result = self.build()
        self.assertEqual(result["asOf"], "2026-11-27")
        self.assertEqual(result["periods"]["day"]["items"], [])
        week = result["periods"]["week"]
        self.assertEqual((week["from"], week["to"], week["expectedPairs"]), (DAYS[1], DAYS[6], 5))
        item, = week["items"]
        self.assertEqual((item["managers"], item["mixed"], item["decrease"], item["increase"]), (2, ["A"], ["B"], []))
        detail = item["funds"][0]
        self.assertEqual((detail["increases"], detail["decreases"], detail["netQuantity"], detail["deltaPp"]), (1, 1, 0, 5))
        self.assertEqual((detail["first"], detail["last"]), (DAYS[2], DAYS[3]))
        events = result["events"][item["code"]]
        self.assertEqual(len(events), 4)
        self.assertTrue(all(e["ticker"] != "444440" for e in events))
        self.assertFalse(any(e["quantityChange"] == 0 for e in events))
        self.assertTrue(all("deltaPp" in e and e["from"] < e["date"] for e in events))

    def test_gaps_are_never_daily_events_even_with_exact_endpoints(self):
        for ticker in ("111110", "222220"):
            self.put(ticker, DAYS[1], [row(10)])
            self.put(ticker, DAYS[5], [row(20)])
            self.put(ticker, DAYS[6], [row(21)])
        self.put("333330", DAYS[1], [row(1)])
        self.put("333330", DAYS[6], [row(200)])
        week = self.build()["periods"]["week"]
        coverage = {item["ticker"]: item for item in week["coverage"]}
        self.assertTrue(coverage["333330"]["hasEndpoints"])
        self.assertEqual(coverage["333330"]["observedPairs"], 0)
        self.assertEqual(coverage["111110"]["observedPairs"], 1)
        item, = week["items"]
        self.assertEqual(item["increase"], ["A", "B"])
        self.assertEqual([f["netQuantity"] for f in item["funds"]], [11, 11])
        self.assertEqual([f["first"] for f in item["funds"]], [DAYS[6], DAYS[6]])

    def test_missing_quantities_cash_and_incomplete_files_are_not_events(self):
        for ticker in ("111110", "222220"):
            self.put(ticker, DAYS[5], [row(None), {**row(4), "code":"KRW-CASH", "assetType":"cash"}])
            self.put(ticker, DAYS[6], [row(15), {**row(0), "code":"KRW-CASH", "assetType":"cash"}])
        day = self.build()["periods"]["day"]
        self.assertFalse(day["items"])
        self.assertEqual(day["coverage"][0]["missingQuantityRows"], 1)
        self.assertIsNone(basket({"complete": False}, DAYS[6]))

    def test_entries_exits_select_actual_nonzero_position(self):
        cash = {**row(3), "code":"KRW-CASH", "assetType":"cash"}
        self.put("111110", DAYS[5], [cash])
        self.put("111110", DAYS[6], [row(4, 0.07)])
        self.put("222220", DAYS[5], [row(2, 0.03)])
        self.put("222220", DAYS[6], [cash])
        day = self.build()["periods"]["day"]
        item, = day["items"]
        self.assertEqual((item["increase"], item["decrease"]), (["A"], ["B"]))
        self.assertEqual([f["deltaPp"] for f in item["funds"]], [0.07, -0.03])
        self.assertEqual([f["netQuantity"] for f in item["funds"]], [4, -2])

    def test_no_double_count_isin_or_unqualified_foreign_tickers(self):
        self.assertEqual(security_key("KR7005930003"), "005930")
        self.assertIsNone(security_key("KR7005930004"))
        self.assertEqual(security_key("005930 ks Equity"), "005930")
        self.assertEqual(security_key("US0378331005"), "US0378331005")
        self.assertEqual(security_key("002371 c2 Equity"), "002371 C2 EQUITY")
        self.assertIsNone(security_key("AAPL"))
        self.assertIsNone(security_key("NQZ6 INDEX"))
        self.assertEqual(security_key("US67066G1040"), security_key("NVDA US Equity"))
        self.assertNotEqual(security_key("US67066G1040"), security_key("NVDA MM Equity"))
        self.assertEqual(security_key("JP3827200001"), security_key("5801 JP Equity"))
        self.assertNotEqual(security_key("CNE100000296"), security_key("1211 HK Equity"))
        self.assertEqual(prior_month(date(2024, 3, 31)), date(2024, 2, 29))
        self.assertIsNone(self.build()["asOf"])


if __name__ == "__main__":
    unittest.main()
