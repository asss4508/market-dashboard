import unittest
from datetime import date, timedelta
from etf_signal_study import study


class EventStudyTests(unittest.TestCase):
    def test_returns_start_after_observable_signal_and_deduplicate(self):
        days = [(date(2026, 11, 2) + timedelta(days=i)).isoformat() for i in range(4)]
        prices = {d: {"123456": (p, 100, 20000, "KOSDAQ", 1000)} for d,p in zip(days, (90, 100, 105, 115))}
        benchmark = {"KOSDAQ": dict(zip(days, (95, 100, 103, 110)))}
        funds = [{"strategy":"액티브","ticker":t} for t in ("a","b")]
        def event(day, ticker, stamp):
            return {"date":day,"ticker":ticker,"kind":"entry","availableAt":stamp+"T20:00:00+09:00"}
        events = [event(days[0],t,days[0]) for t in ("a","b")] + [event(days[1],"b",days[2])]
        data = {"sessions":days,"asOf":days[-1],"stocks":{"123456":{"events":events}}}
        result = study(data, prices, funds, benchmark)
        first = result["rows"][0]
        self.assertEqual((first["n"], first["dates"]), (1,1))
        self.assertAlmostEqual(first["meanPct"], 5)
        self.assertAlmostEqual(first["excessPct"], 2)
        self.assertEqual(result["excluded"]["lateOrUnknownEvents"], 1)
        self.assertIsNone(result["rows"][1]["meanPct"])
        prices[days[2]]["123456"] = (105, 100, 20000, "KOSDAQ", 2000)
        self.assertEqual(study(data, prices, funds, benchmark)["rows"][0]["n"], 0)
