import unittest
from datetime import date

from data_pipeline import CollectionError
from fsc_cds import extract


class CDSReportTests(unittest.TestCase):
    def setUp(self):
        self.report = ("CDS Premium(bp)\n'24년말 '25년말 12월말 12월30일 1월2일 전일비 전월말비 '25말비\n"
                       "한국 37.8 21.8 24.1 23.7 23.3 ↓0.38bp ↓0.80bp ↑1.49bp\n"
                       "1) CDS(5Y)의 전일 및 금일 수치는 전 영업일 기준\nCommodity(달러)")

    def test_observation_uses_prior_session_even_across_year_end(self):
        self.assertEqual(extract(self.report, date(2026, 1, 2)), ("2025-12-30", 23.3))

    def test_different_tenor_or_report_date_is_rejected(self):
        with self.assertRaises(CollectionError):
            extract(self.report.replace("5Y", "10Y"), date(2026, 1, 2))
        with self.assertRaises(CollectionError):
            extract(self.report, date(2026, 1, 5))

    def test_missing_current_observation_is_not_replaced_by_prior_quote(self):
        with self.assertRaises(CollectionError):
            extract(self.report.replace("23.3", "-"), date(2026, 1, 2))
