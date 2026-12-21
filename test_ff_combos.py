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


if __name__ == "__main__":
    unittest.main()
