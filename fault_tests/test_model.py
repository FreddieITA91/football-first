"""Scenario 7: model safety."""
from datetime import timedelta
import random
import unittest
import ff_daily_model as model
from ff_daily import stamp
from fault_tests.base import Base, build, check_probs, dt, evidence, fixture, result, T


def league(n, score_fn, teams=("h", "a", "c", "d", "e", "f"), t0=T, comp="BL1", season="2026"):
    rows = []
    for i in range(n):
        home, away = teams[i % len(teams)], teams[(i + 1 + i // len(teams)) % len(teams)]
        if home == away:
            away = teams[(i + 2) % len(teams)]
        f = {**fixture(f"L{i}", t0 - timedelta(days=60 - i), home, away), "competition": comp, "season": season}
        r = result(f, "alpha", t0 - timedelta(minutes=5), score_fn(i))
        r["tactical"] = []
        rows.append(r)
    return rows


class Model(Base):
    def test_insufficient_history_skipped(self):
        f, rows = build(T, T + timedelta(hours=2), history=2)
        r = self.run_engine(T, rows)
        self.assert_no_model_forecast(r)
        self.assertEqual(r["skips"].get("market_only_forecast"), 1)
        rows["market"] = []
        (self.root / "shadow.sqlite3").unlink()
        r = self.run_engine(T, rows)
        self.assertEqual(r["predictions_added"], 0)
        self.assertEqual(r["skips"].get("insufficient_verified_history"), 1)

    def test_brand_new_team_skipped(self):
        f, rows = build(T, T + timedelta(hours=2))
        rows["fixture"][0]["away"] = "newcomer"
        r = self.run_engine(T, rows)
        self.assert_no_model_forecast(r)

    def test_other_season_or_competition_history_ignored(self):
        f, rows = build(T, T + timedelta(hours=2))
        for row in rows["result"]:
            row["season"] = "2025"
        self.assert_no_model_forecast(self.run_engine(T, rows))

    def test_future_observed_history_not_leaked(self):
        f = {**fixture("x", T + timedelta(hours=2), "h", "a"), "status": "SCHEDULED"}
        hist = league(30, lambda i: [1, 1])
        for r in hist:
            r["observed_at"] = dt(T + timedelta(minutes=1))
        self.assertIsNone(model.forecast(f, hist, [], [], T, stamp))


class Probabilities(unittest.TestCase):
    def assert_valid(self, hist, label):
        f = {**fixture("x", T + timedelta(hours=2), "h", "a"), "status": "SCHEDULED"}
        try:
            p = model.forecast(f, hist, [], [], T, stamp)
        except (ZeroDivisionError, ValueError, OverflowError) as exc:
            self.fail(f"{label}: forecast crashed with {exc!r}")
        self.assertIsNotNone(p, label)
        self.assertIn("strength", p["profiles"], label)
        check_probs(self, p["profiles"])

    def test_random_histories(self):
        rng = random.Random(7)
        for trial in range(25):
            self.assert_valid(league(30, lambda i: [rng.randint(0, 6), rng.randint(0, 6)]), f"trial {trial}")

    def test_all_goalless(self):
        self.assert_valid(league(30, lambda i: [0, 0]), "0-0")

    def test_one_sided_extreme(self):
        self.assert_valid(league(30, lambda i: [9, 0]), "9-0")

    def test_bounded_max_scores(self):
        # 40 is the engine's own upper bound for an admissible regulation score.
        self.assert_valid(league(30, lambda i: [40, 0]), "40-0")
        self.assert_valid(league(30, lambda i: [40, 40]), "40-40")
