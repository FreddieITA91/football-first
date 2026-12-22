import unittest

import ff_daily_markets as markets
import ff_daily_model as model
import ff_dashboard as dash


class CombosTest(unittest.TestCase):
    def test_combos_in_band_with_shift_and_min_odds(self):
        lh, la = markets.implied_rates(0.45, 0.28, 0.5, model.MARKET_RHO)
        c = markets.combos(markets.score_matrix(lh, la, model.MARKET_RHO))
        self.assertIn("combo_1x_mg1-4", c)
        for k, v in c.items():
            self.assertTrue(markets.COMBO_BAND[0] <= v["p_model"] <= markets.COMBO_BAND[1])
            self.assertAlmostEqual(v["p"], min(v["p_model"] + markets.COMBOS[k][2], 0.97), places=3)
            self.assertAlmostEqual(v["min_odds"], round(markets.COMBO_SAFETY / v["p"], 2))

    def test_top_three_likeliest_without_twins(self):
        for lh, la in ((1.2, 0.9), (1.8, 1.0), (1.5, 1.3), (2.2, 0.7), (1.0, 0.8)):
            c = markets.combos(markets.score_matrix(lh, la, model.MARKET_RHO))
            ps = [v["p"] for v in c.values()]
            self.assertLessEqual(len(c), markets.COMBO_TOP)
            self.assertEqual(ps, sorted(ps, reverse=True))
            self.assertFalse({"combo_1x_mg1-3", "combo_1x_u3.5"} <= set(c))
        self.assertTrue(markets.COMBOS["combo_1x_o2.5"][1](2, 1) and not markets.COMBOS["combo_1x_o2.5"][1](1, 1))
        self.assertTrue(markets.COMBOS["combo_1x_u3.5"][1](0, 0) and not markets.COMBOS["combo_1x_u3.5"][1](1, 2))

    def test_out_of_band_dropped(self):
        m = markets.score_matrix(4.0, 0.2, -0.1)  # home 1-2 goals is unlikely: outside the tested band
        self.assertNotIn("home_multigol_1-2", markets.combos(m))

    def test_matrix_sums_to_one_with_market_rho(self):
        m = markets.score_matrix(1.4, 1.1, model.MARKET_RHO)
        self.assertAlmostEqual(sum(map(sum, m)), 1.0, places=3)

    def test_combo_track(self):
        rows = [{"score_ft": "2-1", "combos": {"combo_1x_mg1-4": {"label": "x", "p": 0.7}, "home_multigol_1-2": {"label": "y", "p": 0.6}}},
                {"score_ft": "0-0", "combos": {"combo_1x_mg1-4": {"label": "x", "p": 0.8}}},
                {"score_ft": None, "combos": {"combo_1x_mg1-4": {"label": "x", "p": 0.8}}}]
        t = dash.combo_track(rows)
        self.assertEqual(t["combo_1x_mg1-4"]["n"], 2)
        self.assertEqual(t["combo_1x_mg1-4"]["hit"], 0.5)
        self.assertEqual(t["combo_1x_mg1-4"]["p"], 0.75)
        self.assertEqual(t["home_multigol_1-2"]["hit"], 1.0)
        self.assertEqual(t["combo_1x_mg1-3"]["n"], 0)


    def test_alternative_is_the_likeliest_combo_above_the_leg(self):
        row = {"score_ft": "2-1", "combos": {"combo_1x_mg1-4": {"label": "a", "p": 0.6946, "min_odds": 1.48},
                                             "home_multigol_1-3": {"label": "b", "p": 0.7307, "min_odds": 1.41}}}
        alt = dash.alternative(row, 0.689)
        self.assertEqual((alt["key"], alt["min_odds"], alt["hit"]), ("home_multigol_1-3", 1.41, 1))
        self.assertIsNone(dash.alternative(row, 0.75))
        self.assertIsNone(dash.alternative({"combos": None}, 0.5))
        self.assertIsNone(dash.alternative({**row, "score_ft": None}, 0.6)["hit"])


if __name__ == "__main__":
    unittest.main()
