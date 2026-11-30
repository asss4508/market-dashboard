import unittest
from datetime import date

from breadth import parse_release


class PublicBreadthTest(unittest.TestCase):
    def sample(self):
        return {"quote_as_of_iso": "2026-11-27", "quote_as_of": "20261127",
                "generated_at": "2026-11-30T18:17:00+09:00", "license": {"id": "aiksd-public-1.1"},
                "market_breadth": {"up": 6, "down": 1, "flat": 3, "total": 10},
                "highs_lows_52w": {"n_high": 1, "n_low": 0}}

    def test_uses_session_date_and_includes_unchanged_in_ratio(self):
        day, stamp, values = parse_release(self.sample(), date(2026, 12, 1))
        self.assertEqual(day, "2026-11-27")
        self.assertTrue(stamp.startswith("2026-11-30"))
        self.assertEqual(values["breadth_up_pct"], 60)

    def test_rejects_partial_counts_or_future_publications(self):
        bad = self.sample()
        bad["market_breadth"]["total"] = 11
        with self.assertRaises(ValueError):
            parse_release(bad, date(2026, 12, 1))
        with self.assertRaises(ValueError):
            parse_release(self.sample(), date(2026, 11, 29))
