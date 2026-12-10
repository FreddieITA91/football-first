from datetime import datetime, timedelta, timezone
import unittest

import ff_daily_cup as cup
import ff_daily_model as model
import ff_daily_select as select

T = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def stamp(value):
    return datetime.fromisoformat(value)


def game(comp, home, away, score, days):
    at = (T - timedelta(days=days)).isoformat()
    return {"competition": comp, "season": "2026", "home": home, "away": away, "score": score,
            "final_at": at, "observed_at": at, "match_id": f"{comp}-{home}-{away}-{days}"}


def league(comp, strong, weak, n=12):
    """A league where `strong` wins 3-0 at home and 2-0 away; other clubs draw 1-1."""
    rows = []
    for i in range(n):
        rows.append(game(comp, strong, f"{comp}-x{i}", [3, 0], 10 + i * 7))
        rows.append(game(comp, f"{comp}-y{i}", strong, [0, 2], 13 + i * 7))
        rows.append(game(comp, weak, f"{comp}-z{i}", [1, 1], 11 + i * 7))
    return rows


class CupProfile(unittest.TestCase):
    def test_league_form_and_strength_set_the_rates(self):
        hist = league("PL", "fd-ars", "fd-mid") + league("DED", "fd-psv", "fd-twe")
        f = {"competition": "CL", "home": "fd-ars", "away": "fd-twe", "match_id": "m", "season": "2026"}
        p = cup.profile(hist, f, T, stamp)
        self.assertEqual(p["leagues"], ["PL", "DED"])
        self.assertGreater(p["home"], .6)
        self.assertAlmostEqual(p["home"] + p["draw"] + p["away"], 1, places=6)
        # The same club form counts more in a stronger league.
        g = {**f, "home": "fd-psv", "away": "fd-mid"}
        q = cup.profile(hist, g, T, stamp)
        self.assertLess(q["home"], p["home"])
        # Only cups; old or future results do not count.
        self.assertIsNone(cup.profile(hist, {**f, "competition": "SA"}, T, stamp))
        self.assertIsNone(cup.profile(hist, f, T - timedelta(days=400), stamp))

    def test_club_without_league_form_is_read_as_other(self):
        hist = league("SA", "fd-int", "fd-gen")
        f = {"competition": "CL", "home": "fd-bodo", "away": "fd-int", "match_id": "m", "season": "2026"}
        p = cup.profile(hist, f, T, stamp)
        self.assertEqual(p["leagues"], [None, "SA"])
        self.assertGreater(p["away"], p["home"])

    def test_forecast_uses_cup_profile_only_without_a_price(self):
        hist = league("PL", "fd-ars", "fd-mid") + league("DED", "fd-psv", "fd-twe")
        f = {"competition": "CL", "home": "fd-ars", "away": "fd-twe", "match_id": "m", "season": "2026",
             "kickoff": (T + timedelta(hours=8)).isoformat()}
        out = model.forecast(f, hist, [], [], T, stamp)
        self.assertEqual(list(out["profiles"]), ["cup_profile"])
        self.assertEqual(out["markets"]["goals_source"], "cup_profile")
        self.assertIsNotNone(out["markets"]["selection"])
        q = {"provider": "p", "match_id": "m", "kickoff": f["kickoff"], "observed_at": (T - timedelta(hours=1)).isoformat(),
             "payload_hash": "h", "source_ref": "r", "market": "1X2_FT", "decimal": [2.0, 3.6, 3.9]}
        priced = model.forecast(f, hist, [{**q, "bookmaker": "a"}, {**q, "bookmaker": "b"}], [], T, stamp)
        self.assertIn("market_only", priced["profiles"])
        self.assertIn("cup_profile", priced["profiles"])
        self.assertEqual(priced["diagnostics"]["cup_profile"]["leagues"], ["PL", "DED"])

    def test_only_this_season_counts_and_cup_tables_calibrate_the_choice(self):
        hist = league("PL", "fd-ars", "fd-mid")
        old = [game("PL", "fd-ars", f"fd-o{i}", [0, 4], 200 + i) for i in range(10)]  # Before 1 July.
        f = {"competition": "CL", "home": "fd-ars", "away": "fd-zzz", "match_id": "m", "season": "2026"}
        self.assertEqual(cup.profile(hist + old, f, T, stamp)["league_games"], cup.profile(hist, f, T, stamp)["league_games"])
        self.assertEqual(select.calibrated("home", .55, cup.CALIBRATION), cup.CALIBRATION["home"][5])
        self.assertNotEqual(select.calibrated("home", .55, cup.CALIBRATION), select.calibrated("home", .55))



class GlobalElo(unittest.TestCase):
    NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)

    def setUp(self):
        cup.RATINGS = {"a": (1800.0, "2026-12-10T08:00:00+00:00"), "b": (1600.0, "2026-12-10T08:00:00+00:00"),
                       "late": (1500.0, "2026-12-10T13:00:00+00:00")}

    def tearDown(self):
        cup.RATINGS = {}

    def test_expected_score_and_total_are_reproduced(self):
        stamp = datetime.fromisoformat
        p = cup.elo_profile([], {"competition": "EL", "home": "a", "away": "b"}, self.NOW, stamp)
        self.assertAlmostEqual(p["expected"], 1 / (1 + 10 ** (-265 / 400)), places=4)
        self.assertAlmostEqual(p["home"] + p["draw"] / 2, p["expected"], places=2)
        self.assertAlmostEqual(p["lambda_home"] + p["lambda_away"], cup.CUP_TOTAL, places=6)
        self.assertGreater(p["home"], p["away"])
        swap = cup.elo_profile([], {"competition": "EL", "home": "b", "away": "a"}, self.NOW, stamp)
        self.assertLess(swap["home"], swap["away"])

    def test_needs_a_cup_both_ratings_and_no_rating_from_the_future(self):
        stamp = datetime.fromisoformat
        self.assertIsNone(cup.elo_profile([], {"competition": "SA", "home": "a", "away": "b"}, self.NOW, stamp))
        self.assertIsNone(cup.elo_profile([], {"competition": "EL", "home": "a", "away": "x"}, self.NOW, stamp))
        self.assertIsNone(cup.elo_profile([], {"competition": "EL", "home": "a", "away": "late"}, self.NOW, stamp))


class AbsenceChallenger(unittest.TestCase):
    def tearDown(self):
        model.ABSENCES = {}

    def test_missing_goal_contributions_lower_that_side(self):
        stamp = datetime.fromisoformat
        now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        p = {"profiles": {"base": {"home": .45, "draw": .27, "away": .28}},
             "markets": {"goals": {"home_over_0.5": .75, "away_over_0.5": .65}}}
        fixture = {"match_id": "m"}
        self.assertNotIn("absences", model.absence_challenger(p, fixture, now, stamp)["profiles"])
        model.ABSENCES = {"m": {"home": {"attack": .5, "minutes": 1.2}, "away": {"attack": 0.0, "minutes": 0.0},
                                "at": "2026-12-10T11:00:00+00:00"}}
        out = model.absence_challenger(p, fixture, now, stamp)
        a = out["profiles"]["absences"]
        model.ABSENCES["m"]["home"]["attack"] = 0.0
        none = model.absence_challenger({**p, "profiles": {}}, fixture, now, stamp)["profiles"]["absences"]
        self.assertLess(a["home"], none["home"] - .03)
        self.assertGreater(a["away"], none["away"])
        model.ABSENCES["m"]["home"]["attack"] = .5
        self.assertEqual(out["diagnostics"]["absences"]["home"]["attack"], .5)
        model.ABSENCES["m"]["at"] = "2026-12-10T13:00:00+00:00"  # Observed after now: ignored.
        p2 = {"profiles": {"base": {}}, "markets": {"goals": {"home_over_0.5": .75, "away_over_0.5": .65}}}
        self.assertNotIn("absences", model.absence_challenger(p2, fixture, now, stamp)["profiles"])

if __name__ == "__main__":
    unittest.main()
