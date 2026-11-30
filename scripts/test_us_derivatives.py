import json
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

import requests
import collect_us_derivatives as us


DAY = date(2026, 11, 27)


def option_page(stats, day=DAY):
    line = 'f:' + json.dumps([None, None, None, {'data': {'optionsData': stats, 'selectedDate': day.isoformat()}}]) + '\n'
    return '<script>self.__next_f.push(' + json.dumps([1, line]) + ')</script>'


class USDerivativesTest(unittest.TestCase):
    def test_cboe_contract_totals_source_ratio_and_exact_date(self):
        scope = 'SPX + SPXW + SPXO'
        stats = {scope: [{'name': 'VOLUME', 'call': 2, 'put': 3, 'total': 5},
                         {'name': 'OPEN INTEREST', 'call': 0, 'put': 8, 'total': 8}],
                 'ratios': [{'name': scope + ' PUT/CALL RATIO', 'value': '1.50'}]}
        point = us.parse_cboe(option_page(stats), DAY)
        self.assertEqual(point['volumeRatio'], 1.5)
        self.assertIsNone(point['oiRatio'])
        with self.assertRaises(ValueError):
            us.parse_cboe(option_page(stats), DAY, '2026-11-25')
        stats['ratios'][0]['value'] = '1.49'
        with self.assertRaises(ValueError):
            us.parse_cboe(option_page(stats), DAY)
        stats[scope][0]['total'] = 8
        with self.assertRaises(ValueError):
            us.parse_cboe(option_page(stats), DAY)
        self.assertIsNone(us.parse_cboe(option_page(None), DAY, DAY.isoformat()))

    def test_cftc_distinct_contract_scopes_and_missing_position(self):
        code, _, names = us.FUTURES['nasdaq100_futures']
        row = {'report_date_as_yyyy_mm_dd': '2026-11-24T00:00:00.000', 'futonly_or_combined': 'FutOnly',
               'market_and_exchange_names': 'NASDAQ MINI - CHICAGO MERCANTILE EXCHANGE',
               'cftc_contract_market_code': code, 'open_interest_all': '123',
               'lev_money_positions_long': '14', 'lev_money_positions_short': '30'}
        point, = us.parse_cftc([row], code, names, DAY)
        self.assertEqual(point['leveragedNet'], -16)
        self.assertIsNone(point['dealerNet'])
        for rows in ([row, row], [{**row, 'cftc_contract_market_code': '209747'}],
                     [{**row, 'futonly_or_combined': 'Combin'}]):
            with self.assertRaises(ValueError):
                us.parse_cftc(rows, code, names, DAY)

    def test_failure_and_regression_preserve_earlier_verified_data(self):
        old = {'series': {key: {'points': [{'date': '2026-11-24'}], 'asOf': '2026-11-24',
                                'lastSuccessAt': '2026-11-26T20:00:00+00:00'}
                          for key in ('spx_options', 'sp500_futures')}}
        with patch.object(us, 'cboe_updates', side_effect=requests.Timeout()), \
             patch.object(us, 'cftc_updates', return_value=[{'date': '2026-11-17'}]):
            fresh = us.refresh(old, datetime(2026, 11, 27, tzinfo=timezone.utc), None)['series']
        for key, prior in old['series'].items():
            self.assertEqual(fresh[key]['status'], 'cached')
            for field in prior:
                self.assertEqual(fresh[key][field], prior[field])
