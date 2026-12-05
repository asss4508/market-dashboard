from datetime import date
import unittest

from etf_managers_time import parse_prospectus


class TimeManagerTests(unittest.TestCase):
    title = "TIME K바이오액티브"
    today = date(2026, 12, 5)
    report = """타임폴리오 TIME K바이오액티브증권상장지수투자신탁(주식)
간 이 투 자 설 명 서
성명     생년 직위
  책임 1993 과장
  김병석
운용전문 부책임
   고광명   1996 대리
인력 부책임 1995 대리
  이영훈
 (주1) 표 설명
 효력발생일 2026년 11월 20일
"""

    def test_roles_survive_pdf_layout_changes(self):
        row = parse_prospectus(self.report, self.title, self.today)
        self.assertEqual(row, {"lead": ["김병석"], "deputy": ["고광명", "이영훈"], "asOf": "2026-11-20"})

    def test_reject_wrong_fund_future_date_and_unlabelled_person(self):
        for doc in (self.report.replace(self.title, "TIME 코스닥액티브"),
                    self.report.replace("2026년 11월", "2027년 11월"),
                    self.report.replace("인력 부책임 1995", "인력 1995"),
                    self.report.replace("김병석", " ")):
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                parse_prospectus(doc, self.title, self.today)
