"""Scenario 6: market specifics, via the model and the engine."""
from datetime import timedelta
import unittest
import ff_daily_model as model
from ff_daily import stamp
from fault_tests.base import Base, build, dt, evidence, fixture, T

F = fixture("m", T + timedelta(hours=5), "h", "a")


def q(book, at, prices, provider="csv"):
    return {**evidence(provider, f"{book}-{dt(at)}-{prices}", at), "match_id": "m", "kickoff": F["kickoff"],
            "bookmaker": book, "market": "1X2_FT", "decimal": prices}


class Market(unittest.TestCase):
    def test_single_bookmaker_is_not_a_consensus(self):
        rows = [q("one", T - timedelta(minutes=m), [2.0, 3.5, 4.0]) for m in (5, 60)]
        self.assertIsNone(model.market(rows, F, T, stamp))

    def test_absurd_prices_ignored(self):
        for bad in ([1.0, 3.5, 4.0], [1500, 3.5, 4.0], [float("nan"), 3.5, 4.0], [-2.0, 3.5, 4.0],
                    [float("inf"), 3, 3], [0, 3, 3], ["2.0", 3.5, 4.0], [2.0, 3.5]):
            with self.subTest(bad=bad):
                rows = [q("one", T - timedelta(minutes=5), bad), q("two", T - timedelta(minutes=5), bad),
                        q("three", T - timedelta(minutes=5), [2.0, 3.5, 4.0])]
                self.assertIsNone(model.market(rows, F, T, stamp))

    def test_margin_over_30_percent_rejected(self):
        # Overround 1/1.5+2/2.5 = 1.467: not a real 1X2 book (data error or wrong market).
        for prices in ([1.5, 2.5, 2.5], [1.01, 1.01, 1.01]):
            with self.subTest(prices=prices):
                rows = [q(b, T - timedelta(minutes=5), prices) for b in ("one", "two")]
                self.assertIsNone(model.market(rows, F, T, stamp), "absurd overround accepted as market")

    def test_stale_quotes_older_than_6h_excluded(self):
        rows = [q(b, T - timedelta(hours=6, minutes=1), [2.0, 3.5, 4.0]) for b in ("one", "two")]
        self.assertIsNone(model.market(rows, F, T, stamp))
        rows.append(q("one", T - timedelta(hours=1), [2.0, 3.5, 4.0]))
        self.assertIsNone(model.market(rows, F, T, stamp))  # only one fresh book

    def test_future_quotes_never_used(self):
        rows = [q(b, T + timedelta(minutes=1), [2.0, 3.5, 4.0]) for b in ("one", "two")]
        self.assertIsNone(model.market(rows, F, T, stamp))

    def test_two_providers_disagreeing_are_not_mixed(self):
        rows = [q(b, T - timedelta(minutes=5), [1.6, 4.0, 6.0], "pa") for b in ("one", "two")]
        rows += [q(b, T - timedelta(minutes=5), [6.0, 4.0, 1.6], "pb") for b in ("one", "two", "three")]
        provider, fair, movement, books = model.market(rows, F, T, stamp)
        self.assertEqual((provider, books), ("pb", 3))
        self.assertGreater(fair[2], fair[0])
        self.assertAlmostEqual(sum(fair), 1)

    def test_same_book_conflicting_quotes_same_instant_excluded(self):
        at = T - timedelta(minutes=5)
        rows = [q("one", at, [2.0, 3.5, 4.0]), q("one", at, [3.0, 3.5, 2.5]), q("two", at, [2.0, 3.5, 4.0])]
        self.assertIsNone(model.market(rows, F, T, stamp))


class MarketEngine(Base):
    def test_only_one_bookmaker_no_market_profile(self):
        f, rows = build(T, T + timedelta(hours=2), books=("a",))
        p = self.run_engine(T, rows)["predictions_today"][0]
        self.assertIsNone(p["market"])
        self.assertNotIn("combined", p["profiles"])

    def test_absurd_prices_rejected_at_intake(self):
        f, rows = build(T, T + timedelta(hours=2))
        for row, bad in zip(rows["market"], ([1.0, 3, 3], [1001, 3, 3], [-1, 3, 3], [2, 3, "x"])):
            row["decimal"] = bad
        r = self.run_engine(T, rows)
        self.assertEqual(r["rejected_input_rows"].get("market"), 4)
        self.assertIsNone(r["predictions_today"][0]["market"])

    def test_nan_in_snapshot_never_reaches_model(self):
        import ff_daily
        f, rows = build(T, T + timedelta(hours=2))
        rows["market"][0]["decimal"] = [float("nan"), 3.5, 4.0]
        (self.root / "snapshot.json").write_text(__import__("json").dumps(rows))
        (self.root / "snapshot.json").chmod(0o600)
        try:
            r = ff_daily.run(self.root, T)
        except ValueError:
            self.assertFalse((self.root / "daily.json").exists())
            return
        p = r["predictions_today"][0]
        self.assertTrue(p["market"] is None or all(v == v for v in p["market"]["fair_1x2"]))

    def test_stale_quotes_through_engine(self):
        f, rows = build(T, T + timedelta(hours=2), quote_hours=(7, 9))
        p = self.run_engine(T, rows)["predictions_today"][0]
        self.assertIsNone(p["market"])

    def test_margin_over_30_percent_through_engine(self):
        f, rows = build(T, T + timedelta(hours=2))
        for row in rows["market"]:
            row["decimal"] = [1.5, 2.5, 2.5]
        p = self.run_engine(T, rows)["predictions_today"][0]
        self.assertIsNone(p["market"], "a 47% overround book became the market challenger")
