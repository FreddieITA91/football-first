import math
import unittest

import ff_daily_markets as mk


class GoalMarkets(unittest.TestCase):
    def setUp(self):
        self.m = mk.score_matrix(1.6, 1.1, -0.05)
        self.g = mk.goal_markets(self.m)

    def test_matrix_is_a_distribution(self):
        self.assertAlmostEqual(sum(map(sum, self.m)), 1.0, places=12)
        self.assertTrue(all(v >= 0 for row in self.m for v in row))

    def test_lines_agree_with_matrix(self):
        total = lambda k: sum(self.m[x][y] for x in range(len(self.m)) for y in range(len(self.m)) if x + y == k)
        self.assertAlmostEqual(self.g["goals_over_0.5"], 1 - self.m[0][0])
        self.assertAlmostEqual(self.g["goals_over_2.5"], 1 - total(0) - total(1) - total(2))
        self.assertAlmostEqual(self.g["multigol_1-3"], total(1) + total(2) + total(3))
        self.assertAlmostEqual(self.g["multigol_2-4"], total(2) + total(3) + total(4))
        home_zero = sum(self.m[0])
        self.assertAlmostEqual(self.g["home_over_0.5"], 1 - home_zero)
        away_zero = sum(row[0] for row in self.m)
        self.assertAlmostEqual(self.g["btts"], 1 - home_zero - away_zero + self.m[0][0])
        self.assertAlmostEqual(self.g["home"] + self.g["draw"] + self.g["away"], 1.0)

    def test_lines_are_monotone(self):
        over = [self.g[f"goals_over_{mk.label(t)}"] for t in mk.GOAL_LINES]
        self.assertEqual(over, sorted(over, reverse=True))
        self.assertLessEqual(self.g["multigol_1-2"], self.g["multigol_1-3"])
        self.assertLessEqual(self.g["home_multigol_1-2"], self.g["home_multigol_1-3"])
        for key in self.g:
            self.assertTrue(0 <= self.g[key] <= 1, key)

    def test_rejects_bad_rates_and_handles_extremes(self):
        for bad in (0, -1, math.nan, math.inf, 61):
            with self.assertRaises(ValueError):
                mk.score_matrix(bad, 1.0)
        g = mk.goal_markets(mk.score_matrix(40, 0.2))
        self.assertGreater(g["home"], 0.999)
        self.assertGreater(g["goals_over_4.5"], 0.999)

    def test_implied_rates_reproduce_prices(self):
        for rates in ((1.6, 1.1), (2.6, 0.5), (0.9, 1.4), (1.0, 0.8)):
            source = mk.goal_markets(mk.score_matrix(*rates, -0.05))
            for over in (source["goals_over_2.5"], None):
                lh, la = mk.implied_rates(source["home"], source["away"], over)
                self.assertAlmostEqual(lh, rates[0], delta=0.01)
                self.assertAlmostEqual(la, rates[1], delta=0.01)
        # Inconsistent prices: the closest fit, never an exception.
        lh, la = mk.implied_rates(0.7, 0.1, 0.62)
        self.assertTrue(0.05 <= la < lh <= 6)
        self.assertEqual(mk.implied_rates(0.45, 0.28, 0.55), mk.implied_rates(0.45, 0.28, 0.55))


class CountMarkets(unittest.TestCase):
    def test_negative_binomial(self):
        for size in (5.0, 30.0, math.inf):
            p = mk.negative_binomial(5.0, size)
            self.assertAlmostEqual(sum(p), 1.0, places=9)
            self.assertAlmostEqual(sum(k * v for k, v in enumerate(p)), 5.0, delta=0.01)
        poisson = mk.poisson(4.0, mk.MAX_COUNT)
        close = mk.negative_binomial(4.0, 1e9)
        self.assertAlmostEqual(poisson[4], close[4], places=6)
        for bad in ((0, 5), (math.nan, 5), (5, 0)):
            with self.assertRaises(ValueError):
                mk.negative_binomial(*bad)

    def test_corner_and_card_lines(self):
        c = mk.count_markets("corners", 5.5, 4.5)
        lines = [c[f"corners_over_{mk.label(t)}"] for t in mk.CORNER_LINES]
        self.assertEqual(lines, sorted(lines, reverse=True))
        self.assertIn("home_corners_over_4.5", c)
        ind = [0.0] * 200
        side = [mk.negative_binomial(m, mk.COUNT_MODEL["corners"]["size"]) for m in (5.5, 4.5)]
        for x, p in enumerate(side[0]):
            for y, q in enumerate(side[1]):
                ind[min(x + y, 199)] += p * q
        self.assertGreater(c["corners_over_7.5"], sum(ind[8:]))  # Narrower total: the sides are negatively correlated.
        self.assertLess(c["corners_over_11.5"], sum(ind[12:]))
        tot = mk.total_distribution("corners", 5.5, 4.5, mk.COUNT_MODEL["corners"]["size"], *side)
        self.assertAlmostEqual(sum(k * v for k, v in enumerate(tot)), 10.0, places=3)
        d = mk.count_markets("cards", 2.0, 2.4)
        self.assertIn("cards_over_4.5", d)
        self.assertIn("away_cards_over_1.5", d)
        self.assertTrue(all(0 <= v <= 1 for v in {**c, **d}.values()))

    def test_expected_counts_shrink_to_league(self):
        w = mk.COUNT_MODEL["corners"]["weight"]
        mh, ma = mk.expected_counts((8, 6, 3, 5), (5, 4), "corners")
        self.assertAlmostEqual(mh, w * 7 + (1 - w) * 5)
        self.assertAlmostEqual(ma, w * 4 + (1 - w) * 4)


class Truth(unittest.TestCase):
    def test_settles_every_market(self):
        hit = mk.truth((2, 1), corners=[6, 4], cards=[2, 3])
        self.assertEqual(hit["btts"], 1)
        self.assertEqual(hit["goals_over_2.5"], 1)
        self.assertEqual(hit["goals_over_3.5"], 0)
        self.assertEqual(hit["multigol_1-3"], 1)
        self.assertEqual(hit["multigol_4-6"], 0)
        self.assertEqual(hit["home_over_1.5"], 1)
        self.assertEqual(hit["away_multigol_2-3"], 0)
        self.assertEqual(hit["corners_over_9.5"], 1)
        self.assertEqual(hit["corners_over_10.5"], 0)
        self.assertEqual(hit["home_corners_over_5.5"], 1)
        self.assertEqual(hit["cards_over_4.5"], 1)
        self.assertEqual(hit["away_cards_over_2.5"], 1)

    def test_counts_missing_leave_markets_open(self):
        hit = mk.truth((0, 0))
        self.assertFalse(any("corners" in k or "cards" in k for k in hit))
        self.assertEqual(hit["goals_over_0.5"], 0)
        g = mk.goal_markets(mk.score_matrix(1.2, 1.0))
        self.assertEqual(set(hit) - set(g), set())


if __name__ == "__main__":
    unittest.main()
