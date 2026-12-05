from datetime import date
import unittest

from etf_managers_samsung import parse


class ProspectusTest(unittest.TestCase):
    fund = "KoAct 코스닥액티브"
    today = date(2026, 12, 5)
    document = """<간이투자설명서>
    삼성액티브KoAct 코스닥액티브증권상장지수투자신탁[주식]
    성명 생년 직위 운용현황
    김지운 1980 책임(본부장) 5개
    김희덕 1991 부책임(Manager) 6개
    - '책임운용전문인력'은 …
    효력발생일 2026.12. 4
    """

    def test_roles_effective_date_and_missing_deputy(self):
        self.assertEqual(parse(self.document, self.fund, self.today), {
            "lead": ["김지운"], "deputy": ["김희덕"], "asOf": "2026-12-04"})
        self.assertIsNone(parse(self.document.replace("김희덕 1991 부책임(Manager) 6개", ""),
                                self.fund, self.today)["deputy"])

    def test_reject_future_date_mismatched_title_and_incomplete_role(self):
        for sample in [self.document.replace("12. 4", "12. 6"),
                       self.document.replace("코스닥", "코스피"),
                       self.document.replace("부책임(Manager)", "공동담당")]:
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                parse(sample, self.fund, self.today)
