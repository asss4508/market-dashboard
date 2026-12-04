import json
import unittest
from unittest.mock import Mock

from requests import Response

from collect_etf_returns import discontinuities, metrics, snapshots, windows
from etf_returns_midas import ENDPOINT, collect_midas


class ReturnTests(unittest.TestCase):
    def test_midas_accepts_public_nav_json_with_utf8_bom(self):
        session = Mock()
        config = json.dumps({"fund_code": "81642", "ajaxurl": ENDPOINT, "nonce": "fixture"})
        session.get.return_value.content = (
            f'<script>var ma_params = {config};</script>'
            '<ul class="basicTab"><li class="on" data-code="54851"></li></ul>'
        ).encode()
        table = ('<table summary="수익률 데이터"><thead><tr><th>일자</th><th>펀드(원)</th></tr>'
                 '<tr><th>기준가격</th><th>전일대비</th></tr></thead><tbody><tr>'
                 '<td>2026-12-03</td><td>10,000</td><td>0</td><td>0</td><td>0</td>'
                 '</tr></tbody></table>')
        response = Response()
        response.status_code = 200
        response.encoding = "utf-8"
        response._content = json.dumps({"success": True, "data": table}).encode("utf-8-sig")
        session.post.return_value = response
        listing, nav = collect_midas(session, "2026-12-03")
        self.assertEqual(listing, "2026-05-19")
        self.assertEqual(nav, {"2026-12-03": 10000.0})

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
