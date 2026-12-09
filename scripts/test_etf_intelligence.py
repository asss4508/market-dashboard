import unittest
from collections import defaultdict

from build_etf_intelligence import available_at, build, pair_votes, persistence, possible_unit_change, prior_weight_changes, summarize


DAY0, DAY1, DAY2 = "2026-12-02", "2026-12-03", "2026-12-04"


def fund(ticker, issuer, active=True):
    return {"ticker": ticker, "issuer": issuer, "strategy": "액티브" if active else "패시브"}


def snapshot(day, rows):
    return ({code: (q, w, code) for code, q, w in rows}, day + "T18:00:00+09:00")


class IntelligenceTests(unittest.TestCase):
    def test_unique_issuer_denominator_and_mixed_votes(self):
        vote = summarize(set("ABCDEFG"), {i: {1} for i in "ABCD"} | {"E": {-1}}, set(), 8)
        self.assertEqual((vote["score"], vote["net"], vote["participants"], vote["observed"]), (37.5, 3, 5, 7))
        funds = [fund("a1", "A"), fund("a2", "A"), fund("b1", "B"), fund("c1", "C", False)]
        snapshots = {(f["ticker"], DAY0): snapshot(DAY0, [("X", 10, 2)]) for f in funds}
        for f, qty in zip(funds, [12, 7, 12, 30]):
            snapshots[f["ticker"], DAY1] = snapshot(DAY1, [("X", qty, 2)])
        _, _, observed, changes, unknown, _ = pair_votes(funds, DAY0, DAY1,
            lambda t, d: snapshots.get((t, d)), defaultdict(set))
        vote = summarize(observed, changes["X"], unknown["X"], len(observed))
        self.assertEqual(vote, {"inc": ["B"], "dec": [], "mixed": ["A"], "participants": 2,
                                "observed": 2, "net": 1, "score": 50})

    def test_score_measures_confirmed_breadth_even_with_partial_coverage(self):
        issuers = set("ABCDEFGH")
        for direction in (-1, 1):
            for n in (1, 2, 3, 8):
                votes = {i: {direction} for i in sorted(issuers)[:n]}
                self.assertEqual(summarize(set(votes), votes, set(), 8)["score"], direction * 12.5 * n)
        self.assertIsNone(summarize(issuers, {}, set(), 8)["score"])
        self.assertIsNone(summarize(issuers, {}, issuers, 8))
        self.assertEqual(summarize(issuers, {"A": {1}, "B": {-1}}, set(), 8)["score"], 0)
        self.assertEqual(summarize(issuers, {"A": {1}, "B": {-1}}, {"B"}, 8)["score"], 12.5)

    def test_membership_past_sessions_and_daily_candidate_scope(self):
        funds = [fund("x", "X"), fund("p", "P", False)]
        samples = {
            ("x", DAY0): snapshot(DAY0, [("A", 2, 1), ("B", 8, 1.5), ("D", 1, 1)]),
            ("x", DAY1): snapshot(DAY1, [("A", 2, 2), ("C", 5, 1.5), ("E", None, 1)]),
            ("x", DAY2): snapshot(DAY2, [("F", 99, 90)]),
            ("p", DAY0): snapshot(DAY0, [("P", 3, 1)]),
            ("p", DAY1): snapshot(DAY1, [("P", 5, 2)]),
        }
        out = build(funds, [DAY0, DAY1, DAY2], DAY1, lambda t, d: samples.get((t, d)),
                    {("x", "A"), ("x", "B"), ("x", "C"), ("x", "E"), ("p", "P")})
        self.assertNotIn("F", out["stocks"])
        self.assertEqual({s["code"] for s in out["signals"]}, {"B", "C"})
        self.assertIsNone(out["stocks"]["E"]["windows"]["1"])
        self.assertEqual(out["stocks"]["E"]["events"][0]["kind"], "entry")
        self.assertIsNone(out["stocks"]["E"]["events"][0]["quantityChange"])
        self.assertEqual(out["stocks"]["B"]["events"][0]["kind"], "exit")
        self.assertFalse(out["stocks"]["B"]["holders"])
        self.assertIsNone(out["stocks"]["C"]["windows"]["5"])
        # Gaps must not bridge non-adjacent baskets.
        del samples["x", DAY1]
        gap = build(funds[:1], [DAY0, DAY1, DAY2], DAY2, lambda t, d: samples.get((t, d)), set())
        self.assertFalse(gap["signals"])
        self.assertFalse(gap["stocks"]["F"]["events"])

    def test_no_fabricated_prior_window_or_future_publication(self):
        self.assertEqual(available_at(DAY2 + "T08:30:00+00:00", DAY2 + "T14:00:00+09:00"),
                         DAY2 + "T17:30:00+09:00")
        self.assertIsNone(available_at(None, DAY2 + "T14:00:00+09:00"))
        a = {str(i): (10, 5, "X") for i in range(10)}
        b = {s: (20, 5, "X") for s in a}
        self.assertTrue(possible_unit_change(a, b))
        self.assertFalse(possible_unit_change(a, a))
        w = {str(n): {"net": net, "participants": abs(net)} for n, net in [(1, 2), (5, 3), (20, -4)]}
        self.assertEqual(persistence(w), "축소 → 증가 전환")
        self.assertEqual(persistence({**w, "20": None}), "관측 부족")

    def test_relative_magnitude_uses_prior_dated_known_events_only(self):
        dates = {f"2026-11-{d}" for d in (10, 11, 12, 13, 16)}
        events = [{"date": day, "availableAt": day + "T18:00:00+09:00", "quantityChange": 1,
                   "ticker": "F", "deltaPp": -0.5} for day in dates for _ in range(6)]
        today = "2026-11-17"
        contaminated = [dict(events[0], date=today), dict(events[0], availableAt="2026-12-31T18:00:00+09:00"),
                        dict(events[0], availableAt=None), dict(events[0], quantityChange=0),
                        dict(events[0], deltaPp=None), dict(events[0], ticker="other")]
        self.assertEqual(prior_weight_changes({"X": {"events": events + contaminated}}, dates, today),
                         {"F": ([0.5] * 30, 5)})


if __name__ == "__main__":
    unittest.main()
