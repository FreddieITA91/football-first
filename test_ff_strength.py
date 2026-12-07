import unittest
import ff_strength as S


def league(strong="A", rounds=4):
    teams = ["A", "B", "C", "D", "E", "F"]
    out, age = [], 100.0
    for _ in range(rounds):
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                x = 3 if h == strong else 1
                y = 3 if a == strong else (0 if h == strong else 1)
                out.append((h, a, x, y, age))
                age -= 0.5
    return out


class Strength(unittest.TestCase):
    def test_strong_team_favoured_and_probabilities_normalised(self):
        params = S.fit(league(), 0, decay=0.03, prior=2)
        home = S.probabilities(params, "A", "B", -0.1)
        away = S.probabilities(params, "B", "A", -0.1)
        self.assertAlmostEqual(home["home"] + home["draw"] + home["away"], 1, places=9)
        self.assertGreater(home["home"], 0.6)
        self.assertGreater(away["away"], away["home"])
        self.assertGreater(params["att"]["A"], params["att"]["B"])
        self.assertTrue(0 <= home["total_ge_3"] <= 1 and 0 <= home["both_score"] <= 1)

    def test_prior_shrinks_and_rho_moves_draws(self):
        loose = S.probabilities(S.fit(league(rounds=1), 0, prior=0.1), "A", "B")
        tight = S.probabilities(S.fit(league(rounds=1), 0, prior=50), "A", "B")
        self.assertGreater(loose["home"], tight["home"])
        params = S.fit(league(), 0)
        self.assertGreater(S.probabilities(params, "C", "D", -0.15)["draw"],
                           S.probabilities(params, "C", "D", 0.0)["draw"])

    def test_unknown_team_or_empty_history(self):
        self.assertIsNone(S.probabilities(S.fit(league(), 0), "A", "Z"))
        self.assertIsNone(S.fit([], 0))
        self.assertIsNone(S.probabilities(None, "A", "B"))


if __name__ == "__main__":
    unittest.main()
