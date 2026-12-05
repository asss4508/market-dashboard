import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import refresh_personal_flows as flows
from personal_krx_eod import collect_eod


class PersonalFlowsTest(unittest.TestCase):
    day = "2026-12-04"
    values = {"institution": -2_000_001, "individual": 0}

    def published(self, individual=0):
        market = [{"date": self.day, "inst": -2, "retail": individual}]
        tables = {m: market for m in flows.MARKETS}
        line = "12:" + json.dumps(["$", "view", None, {"markets": tables}], separators=(",", ":"))
        html = "<script>self.__next_f.push(" + json.dumps([1, line]) + ")</script>"
        session = Mock()
        session.get.return_value.content = html.encode()
        return session

    def test_independent_sources_verify_each_market_before_saving(self):
        daily = {self.day: self.values}
        with patch("personal_krx_eod.daum_rows", return_value=daily):
            got = collect_eod(self.published(), date(2026, 12, 1), date.fromisoformat(self.day))
            self.assertEqual(got, {m: daily for m in flows.MARKETS})
            with self.assertRaisesRegex(ValueError, "providers disagree"):
                collect_eod(self.published(1), date(2026, 12, 1), date.fromisoformat(self.day))

    def test_missing_settled_session_fails_both_market_pair(self):
        market = {"2026-12-03": self.values}
        fetch = Mock(return_value={m: market for m in flows.MARKETS})
        with self.assertRaisesRegex(ValueError, "missing settled market session"):
            flows.refreshed({}, flows.NPAY, fetch, Mock(), date(2026, 12, 5), {self.day}, None)

    def test_fallback_switches_the_entire_series_and_preserves_legacy(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            legacy = {"2026-12-03": {m: self.values for m in flows.MARKETS}}
            (root / "daily.json").write_text(json.dumps(legacy), encoding="utf-8")
            alternate = {self.day: {**{m: self.values for m in flows.MARKETS}, "source": flows.EOD}}
            with patch.object(flows, "OUTPUT", root), patch.object(flows, "ROOT", root), \
                 patch.object(flows, "datetime", wraps=datetime) as clock, \
                 patch.object(flows, "refreshed", side_effect=[ValueError("missing settled market session"), alternate]):
                clock.now.return_value = datetime(2026, 12, 5, 10, tzinfo=flows.KST)
                self.assertEqual(flows.run(), 0)
            self.assertEqual(flows.read_rows(root / "daily.json"), alternate)
            self.assertEqual(flows.read_rows(root / (flows.NPAY + ".json")), legacy)
            self.assertIn("트레이더AI", (root / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
