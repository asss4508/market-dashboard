import unittest
from datetime import date

from etf_managers_other import parse


class ManagerRolesTest(unittest.TestCase):
    fund = {"brand": "MIDAS", "name": "MIDAS 코스닥액티브"}
    excerpt = """<간이투자설명서> 작성기준일: 2026년 2월 28일
    마이다스 MIDAS 코스닥액티브 증권상장지수투자신탁(주식)
    [2026.04.30 기준]
    성명 생년 직위
    서준현 1989 책임
    이천주 1971 부책임
    김인수 1995 부책임
    (주1) ‘책임운용전문인력’ 정의"""

    def test_table_date_and_multiple_deputies(self):
        result = parse(self.excerpt, self.fund, date(2026, 5, 1))
        self.assertEqual(result, {"lead": ["서준현"], "deputy": ["이천주", "김인수"], "asOf": "2026-04-30"})

    def test_unrecognized_role_incomplete_table_or_wrong_product(self):
        for source in (self.excerpt.replace("김인수 1995 부책임", "김인수 1995 팀장"),
                       self.excerpt.split("(주1)")[0], self.excerpt.replace("코스닥", "코스피")):
            with self.subTest(source=source), self.assertRaises(ValueError):
                parse(source, self.fund, date(2026, 5, 1))

    def test_future_manager_date(self):
        with self.assertRaises(ValueError):
            parse(self.excerpt, self.fund, date(2026, 3, 1))
