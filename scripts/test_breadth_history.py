import unittest
from datetime import date, timedelta

from breadth_history import aggregate, domestic_common


def calendar(count, start=date(2024, 1, 1)):
    return [(start + timedelta(days=i)).strftime("%Y%m%d") for i in range(count)]


def history(days, closes, volumes=None, breaks=()):
    volumes = volumes or [100] * len(closes)
    return [(day, close, volume) for day, close, volume in zip(days, closes, volumes)], set(breaks)


class BreadthHistoryTest(unittest.TestCase):
    def test_counts_compare_with_the_previous_close_and_skip_price_breaks(self):
        days = calendar(4)
        histories = {
            "000001": history(days, [100, 110, 110, 50], breaks=[days[3]]),
            "000002": history(days, [100, 90, 95, 96]),
        }
        rows = {row["date"]: row for row in aggregate(histories, {}, days, record_days=400)}
        self.assertNotIn("2024-01-01", rows)  # nothing to compare on the first day
        self.assertEqual((rows["2024-01-02"]["up"], rows["2024-01-02"]["down"]), (1, 1))
        self.assertEqual((rows["2024-01-03"]["flat"], rows["2024-01-03"]["up"]), (1, 1))
        # The split day is not counted as a decline, only the comparable stock remains.
        self.assertEqual((rows["2024-01-04"]["total"], rows["2024-01-04"]["up"]), (1, 1))
        self.assertEqual(rows["2024-01-02"]["upPct"], 50.0)

    def test_untraded_days_count_as_unchanged(self):
        days = calendar(3)
        histories = {"000001": history(days, [100, 100, 101], volumes=[100, 0, 100])}
        rows = aggregate(histories, {}, days, record_days=400)
        self.assertEqual([(r["flat"], r["up"]) for r in rows], [(1, 0), (0, 1)])

    def test_records_need_history_a_trade_and_a_strict_break_of_the_window(self):
        days = calendar(8)
        closes = [10, 12, 11, 12, 13, 13, 9, 14]
        volumes = [100, 100, 100, 100, 100, 100, 100, 0]
        histories = {"000001": history(days, closes, volumes)}
        rows = {r["date"]: r for r in aggregate(histories, {}, days, record_days=4, record_history=3)}
        self.assertIsNone(rows["2024-01-04"]["high52"])    # the 4-day window is not full yet
        self.assertEqual(rows["2024-01-05"]["high52"], 1)  # 13 beats 12, 11, 12
        self.assertEqual(rows["2024-01-06"]["high52"], 0)  # tie is not a new record
        self.assertEqual(rows["2024-01-07"]["low52"], 1)   # 9 below 12, 13, 13
        self.assertEqual(rows["2024-01-08"]["high52"], 0)  # untraded day is not counted

    def test_records_restart_after_a_price_break(self):
        days = calendar(6)
        histories = {"000001": history(days, [100, 101, 102, 51, 52, 53], breaks=[days[3]]),
                     "000002": history(days, [50] * 6)}  # keeps every day comparable
        rows = {r["date"]: r for r in aggregate(histories, {}, days, record_days=3, record_history=3)}
        self.assertEqual(rows["2024-01-04"]["low52"], 0)   # the halved price is not a record low
        self.assertEqual(rows["2024-01-05"]["high52"], 0)  # too little history since the break
        self.assertEqual(rows["2024-01-06"]["high52"], 1)  # three sessions after the break

    def test_records_wait_for_a_full_year_of_sessions(self):
        days = calendar(5)
        histories = {"000001": history(days, [1, 2, 3, 4, 5])}
        rows = aggregate(histories, {}, days, record_days=364, record_history=2)
        self.assertTrue(all(r["high52"] is None and r["low52"] is None for r in rows))

    def test_records_cover_only_the_given_codes_while_counts_cover_all(self):
        days = calendar(6)
        closes = [10, 11, 12, 13, 14, 15]
        histories = {"000010": history(days, closes), "000015": history(days, closes)}
        rows = aggregate(histories, {}, days, record_days=3, record_history=3, record_codes={"000010"})
        last = rows[-1]
        self.assertEqual((last["up"], last["high52"]), (2, 1))

    def test_domestic_common_shares_match_the_published_population(self):
        self.assertTrue(domestic_common("005930", "KOSPI", "삼성전자"))
        self.assertFalse(domestic_common("005935", "KOSPI", "삼성전자우"))
        self.assertFalse(domestic_common("498390", "KOSDAQ", "한화플러스제5호스팩"))
        self.assertFalse(domestic_common("330590", "KOSPI", "롯데리츠"))
        self.assertFalse(domestic_common("900110", "KOSDAQ", "딥커머스"))
        self.assertFalse(domestic_common("227420", "KONEX", "도부"))

    def test_moving_average_share_uses_kospi_and_kosdaq_and_restarts_on_gaps(self):
        days = calendar(45)
        rising = list(range(100, 145))
        histories = {
            "000001": history(days, rising),
            "000002": history(days, rising[::-1]),
            "000003": history(days, rising),  # KONEX is left out of the average share
        }
        markets = {"000001": "KOSPI", "000002": "KOSDAQ", "000003": "KONEX"}
        rows = {r["date"]: r for r in aggregate(histories, markets, days, record_days=400)}
        self.assertIsNone(rows["2024-01-19"]["ma20"])
        self.assertEqual(rows["2024-01-20"]["ma20"], 50.0)
        self.assertIsNone(rows["2024-02-14"]["ma60"])

        histories = {"000001": history(days, rising, volumes=[100] * 30 + [0] + [100] * 14)}
        rows = {r["date"]: r for r in aggregate(histories, {"000001": "KOSPI"}, days, record_days=400)}
        self.assertEqual(rows["2024-01-30"]["ma20"], 100.0)
        # The untraded day restarts the window, so 20 new sessions are needed again.
        self.assertIsNone(rows["2024-02-14"]["ma20"])


if __name__ == "__main__":
    unittest.main()
