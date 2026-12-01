import unittest

from collect_etf_returns import discontinuities, metrics, snapshots, windows


class ReturnTests(unittest.TestCase):
    def test_calendar_windows_roll_back_on_market_closures(self):
        sessions = ["2025-11-27", "2025-12-30", "2026-10-27", "2026-11-19", "2026-11-26", "2026-11-27"]
        actual = windows("2026-11-27", sessions)
        self.assertEqual(actual["week"]["start"], "2026-11-19")
        self.assertEqual(actual["month"]["start"], "2026-10-27")
        self.assertEqual(actual["year"]["start"], "2025-11-27")
        self.assertEqual(actual["ytd"], actual["year2026"])
        future = windows("2027-01-04", sessions + ["2026-12-30", "2027-01-04"])
        self.assertEqual(future["year2026"], {"start": "2025-12-30", "end": "2026-12-30"})
        self.assertEqual(future["ytd"]["start"], "2026-12-30")

    def test_reference_prefers_common_observations_then_recency(self):
        dates = ["2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"]
        universe = {x: (x, "issuer", "name", "url") for x in ("a", "b")}
        histories = {"a": (dates[1], {dates[1]: 10, dates[2]: 11, dates[3]: 12}),
                     "b": (dates[2], {dates[2]: 9})}
        data = snapshots(dates, histories, {}, {}, universe)
        self.assertEqual(data["asOf"], dates[2])
        self.assertEqual(data["coverage"], 2)
        self.assertEqual(data["alternateDates"][dates[3]]["coverage"], 1)
        histories["b"][1][dates[3]] = 10
        refreshed = snapshots(dates, {"b": histories["b"]}, {"a": "http_403"}, data, universe)
        self.assertEqual(refreshed["asOf"], dates[3])
        self.assertEqual(refreshed["funds"]["a"]["status"], "cached")
        self.assertEqual(refreshed["alternateDates"][dates[1]]["funds"]["a"]["asOf"], dates[1])
        lagging = {"a": (dates[1], {dates[1]: 10}), "b": histories["b"]}
        same = snapshots(dates, lagging, {}, refreshed, universe)
        self.assertEqual(same["asOf"], dates[3])
        self.assertEqual(same["funds"]["a"]["error"], "older_disclosure")

    def test_inception_exact_date_short_history_and_possible_unit_change(self):
        sessions = ["2026-01-05", "2026-06-19", "2026-06-22", "2026-06-23"]
        nav = dict(zip(sessions[1:], [20, 10, 11]))
        periods = {"inception": {"start": None, "end": sessions[3]},
                   "year": {"start": sessions[0], "end": sessions[3]},
                   "week": {"start": sessions[2], "end": sessions[3]}}
        result = metrics(periods, sessions[1], nav, discontinuities(nav, sessions))
        self.assertEqual(result["year"]["reason"], "not_listed")
        self.assertEqual(result["inception"]["reason"], "nav_break")
        self.assertEqual(result["week"]["value"], 10)
        self.assertEqual(metrics(periods, sessions[0], nav)["inception"]["reason"], "missing_nav")
        self.assertEqual(metrics(periods, None, nav)["inception"]["reason"], "missing_listing")
