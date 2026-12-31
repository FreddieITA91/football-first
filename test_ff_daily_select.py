from datetime import datetime, timedelta, timezone
import unittest

import ff_daily
import ff_daily_markets as markets
import ff_daily_model as model
import ff_daily_page as page
import ff_daily_select as select

T = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)


def stamp(value):
    return datetime.fromisoformat(value)


def venue(level, n=8):
    """(values, counts, league) with every club at the league level."""
    return (level[0], level[1], level[1], level[0]), (n, n), level


class CountModels(unittest.TestCase):
    def test_more_own_volume_and_market_strength_raise_the_mean(self):
        league = (13.9, 11.4)
        cross = venue((4.8, 4.0))
        mh, ma = select.expected_v2("shots", venue(league), cross)
        self.assertTrue(10 < mh < 18 and 8 < ma < 15)
        busy = ((20.0, 11.4, 11.4, 13.9), (8, 8), league)
        self.assertGreater(select.expected_v2("shots", busy, cross)[0], mh)
        favoured = select.expected_v2("shots", venue(league), cross, [.7, .18, .12])
        self.assertGreater(favoured[0], mh)
        self.assertLess(favoured[1], ma)

    def test_short_history_is_pulled_to_the_league(self):
        lg = (5.0, 4.0)
        one = select.shrunk((15.0, 5.0, 4.0, 4.0), (1, 8), lg)
        self.assertAlmostEqual(one[0], (15 + 3 * 5) / 4)
        self.assertAlmostEqual(one[1], 5.0)

    def test_probabilities_cover_every_line(self):
        p = select.probabilities("sot", 4.8, 4.0)
        self.assertEqual(len(p), len(markets.SOT_LINES) + 2 * len(markets.TEAM_SOT_LINES))
        self.assertGreater(p["sot_over_6.5"], p["sot_over_9.5"])

    def test_truth_settles_shots_and_shots_on_target(self):
        hit = markets.truth((1, 0), shots=(15, 9), sot=(5, 2))
        self.assertEqual((hit["shots_over_22.5"], hit["shots_over_24.5"], hit["home_shots_over_13.5"]), (1, 0, 1))
        self.assertEqual((hit["sot_over_6.5"], hit["sot_over_7.5"], hit["away_sot_over_2.5"]), (1, 0, 0))


class CardsV3(unittest.TestCase):
    def test_balance_and_card_prone_clubs_raise_expected_cards(self):
        main, cross = venue((1.9, 2.1)), venue((11.4, 11.8))
        calm = ((1.5, 1.5), (2.0, 2.0))
        lopsided = select.expected_cards_v3(main, cross, [.70, .18, .12], calm, .5)
        balanced = select.expected_cards_v3(main, cross, [.36, .30, .34], calm, .5)
        self.assertGreater(sum(balanced), sum(lopsided))
        prone = select.expected_cards_v3(main, cross, [.36, .30, .34], ((3.0, 2.0), (2.0, 2.0)), .5)
        self.assertGreater(prone[0], balanced[0])
        self.assertTrue(all(2 < sum(x) < 7 for x in (lopsided, balanced, prone)))

    def test_team_cards_counts_all_venues_and_needs_five_games(self):
        f = {"match_id": "x", "competition": "SA", "season": "2026", "home": "a", "away": "b"}

        def game(i, home, away, cards):
            at = (T - timedelta(days=10 - i)).isoformat()
            return {"match_id": f"m{i}", "competition": "SA", "season": "2026", "home": home, "away": away,
                    "final_at": at, "observed_at": at, "tactical": [{"metrics": {"cards": cards}, "observed_at": at}]}
        rows = [game(i, "a", "c", [2, 1]) if i % 2 else game(i, "c", "a", [3, 1]) for i in range(4)]
        self.assertIsNone(model.team_cards(rows, f, T, stamp, "a"))
        rows.append(game(5, "a", "d", [2, 1]))
        own, provoked = model.team_cards(rows, f, T, stamp, "a")
        self.assertAlmostEqual(own, (2 + 1 + 2 + 1 + 2) / 5)
        self.assertAlmostEqual(provoked, (1 + 3 + 1 + 3 + 1) / 5)
        self.assertEqual(model.season_games(rows, f, T, stamp, "a"), 5)


class Choice(unittest.TestCase):
    def test_clear_favourite_is_a_strong_read_and_alternatives_follow(self):
        probs = {"home": .88, "draw": .08, "away": .04, "btts": .45, "goals_over_2.5": .55}
        out = select.choose("SA", probs)
        # An 88% favourite is above the pick cap: the match is a strong read, the pick is another market.
        self.assertTrue(out["strong"])
        self.assertLessEqual(out["chosen"]["probability"], select.MAX_PICK)
        self.assertIn(("home", "yes"), [(a["key"], a["side"]) for a in out["alternatives"]])
        self.assertEqual(len(out["alternatives"]), 3)
        self.assertIsNone(select.choose("XX", probs))

    def test_pick_skips_reads_above_the_cap_and_keeps_them_as_alternatives(self):
        probs = {"home": .90, "draw": .07, "away": .03, "btts": .45, "goals_over_2.5": .55}
        out = select.choose("SA", probs)
        self.assertLessEqual(out["chosen"]["probability"], select.MAX_PICK)
        self.assertIn("home", [a["key"] for a in out["alternatives"]])
        # Nothing under the cap: the best read stays the pick.
        only = select.choose("SA", {"home": .95, "draw": .04, "away": .01})
        self.assertEqual((only["chosen"]["key"], only["chosen"]["side"]), ("home", "yes"))

    def test_pick_skips_a_side_stated_below_its_base_rate(self):
        # The Kairat-Craiova case: away 44%, so "1X" (no away) is 56%, far below its usual rate.
        probs = {"home": .27, "draw": .29, "away": .44, "btts": .52, "goals_over_2.5": .45}
        out = select.choose("SA", probs, recalibration={"version": "id", "a": 0.0, "b": 1.0})
        chosen = out["chosen"]
        self.assertGreaterEqual(chosen["probability"], chosen["base_rate"])
        ranked = [out["chosen"]] + out["alternatives"]
        self.assertIn(("away", "no"), [(r["key"], r["side"]) for r in ranked])  # Kept as an alternative.
        # Only reads below their base rate: the rule falls back to the best one under the cap.
        only = select.choose("SA", {"away": .44})
        self.assertEqual((only["chosen"]["key"], only["chosen"]["side"]), ("away", "no"))

    def test_multigol_is_only_played_on_its_range(self):
        probs = {"home": .3, "draw": .3, "away": .4, "home_multigol_2-3": .2, "multigol_2-4": .3,
                 "away_multigol_1-3": .7}
        out = select.choose("SA", probs)
        shown = [out["chosen"]] + out["alternatives"]
        self.assertFalse([r for r in shown if "multigol" in r["key"] and r["side"] == "no"])
        self.assertIn(("away_multigol_1-3", "yes"), [(r["key"], r["side"]) for r in shown])

    def test_total_shots_are_never_picked(self):
        probs = {"home": .45, "draw": .28, "away": .27, "away_shots_over_11.5": .68, "away_sot_over_3.5": .3}
        out = select.choose("SA", probs)
        shown = [out["chosen"]] + out["alternatives"]
        self.assertFalse([r for r in shown if r["family"] == "Tiri"])
        self.assertEqual((out["chosen"]["key"], out["chosen"]["side"]), ("away", "no"))  # The most probable read.

    def test_pick_is_probable_but_not_obvious(self):
        probs = {"home": .20, "draw": .30, "away": .50, "away_over_1.5": .512, "away_over_0.5": .824,
                 "away_multigol_1-3": .72}
        out = select.choose("PL", probs)
        self.assertTrue(out["playable"])
        self.assertEqual(out["chosen"]["key"], "away_multigol_1-3")  # Not the 51% read, nor the 82% at fair 1.21.
        quote = lambda o: {("away_over_0.5", "yes"): {"odds": o, "bookmaker": "bet365", "provider": "x"}}
        self.assertEqual(select.choose("PL", probs, prices=quote(1.32))["chosen"]["key"], "away_over_0.5")
        self.assertEqual(select.choose("PL", probs, prices=quote(1.10))["chosen"]["key"], "away_multigol_1-3")

    def test_an_edge_too_large_is_not_a_bargain(self):
        self.assertTrue(select.pays("away", .72, {"odds": 1.50}))
        self.assertFalse(select.pays("away", .72, {"odds": 1.40}))
        self.assertFalse(select.pays("away", .83, {"odds": 2.00}))
        self.assertFalse(select.pays("away", .72, None))

    def test_nothing_playable_is_said(self):
        out = select.choose("PL", {"home": .40, "draw": .30, "away": .30})
        self.assertFalse(out["playable"])  # "12" at 70%: 67% once prudent, under the 68% threshold.

    def test_only_lines_the_bookmaker_lists_are_picked(self):
        probs = {"home": .45, "draw": .28, "away": .27, "home_over_1.5": .75, "home_over_0.5": .9}
        free = select.choose("SA", probs)
        self.assertEqual(free["chosen"]["key"], "home_over_1.5")
        listed = select.choose("SA", probs, offered={"home_over": {"home_over_2.5"}})
        self.assertNotIn("home_over_1.5", [r["key"] for r in [listed["chosen"]] + listed["alternatives"]])
        self.assertEqual((select.line_group("away_sot_over_4.5"), select.line_group("goals_over_2.5")),
                         ("away_sot_over", None))

    def test_bookmaker_lines_are_prices_all_day(self):
        from datetime import datetime, timedelta, timezone
        import ff_daily_model as model
        now = datetime(2026, 12, 3, 20, tzinfo=timezone.utc)
        row = {"match_id": "m", "provider": "bzzoiro-sports-data", "bookmaker": "bsd-consensus",
               "market": "KEY:home_over_1.5", "decimal": [1.7, 2.05], "observed_at": (now - timedelta(hours=12)).isoformat()}
        prices = model.best_prices([row], {"match_id": "m"}, now, datetime.fromisoformat)
        self.assertEqual(sorted(prices), [("home_over_1.5", "no"), ("home_over_1.5", "yes")])
        self.assertEqual(model.offered(prices), {"home_over": {"home_over_1.5"}})

    def test_team_shots_on_target_overs_are_never_picked(self):
        """Owner 2026-12-20: the book's team line is one unit higher; unders stay."""
        probs = {"home": .45, "draw": .28, "away": .27, "home_sot_over_4.5": .8, "away_sot_over_3.5": .75}
        out = select.choose("SA", probs)
        shown = [out["chosen"]] + out["alternatives"]
        self.assertFalse([r for r in shown if "_sot_over_" in r["key"] and r["side"] == "yes"])

    def test_straight_1x2_below_minimum_is_not_picked(self):
        probs = {"home": .22, "draw": .25, "away": .53, "away_goals_over_0.5": .74}
        out = select.choose("PD", probs)
        self.assertNotEqual((out["chosen"]["key"], out["chosen"]["side"]), ("away", "yes"))
        strong = select.choose("PD", {"home": .1, "draw": .18, "away": .72, "away_goals_over_0.5": .74})
        self.assertEqual(strong["chosen"]["key"], "away")

    def test_cards_are_never_picked(self):
        out = select.choose("SA", {"home": .45, "draw": .28, "away": .27, "cards_over_4.5": .2, "btts": .52})
        self.assertFalse([r for r in [out["chosen"]] + out["alternatives"] if r["family"] == "Cartellini"])

    def test_serie_b_ranks_with_serie_a_base_rates(self):
        import ff_daily_bsd, ff_daily_fdcouk
        self.assertIs(select.frozen_rates("SB"), select.PARAMS["base_rates"]["SA"])
        probs = {"home": .5, "draw": .27, "away": .23, "goals_over_2.5": .48}
        self.assertEqual(select.choose("SB", probs), select.choose("SA", probs))
        self.assertEqual((ff_daily_bsd.CUP_LEAGUES["SB"], ff_daily_fdcouk.DIVISIONS["SB"]), (100, "I2"))

    def test_corners_are_never_picked(self):
        out = select.choose("SA", {"home": .45, "draw": .28, "away": .27, "corners_over_9.5": .2, "btts": .52})
        self.assertFalse([r for r in [out["chosen"]] + out["alternatives"] if r["family"] == "Angoli"])

    def test_balanced_match_without_signal_is_weak(self):
        out = select.choose("SA", {"home": .36, "draw": .29, "away": .35, "btts": .52})
        self.assertFalse(out["strong"])

    def test_patterns(self):
        th = select.PARAMS["patterns"]
        tags = select.patterns([.36, .29, .35], th["exp_goals"][1] + .1,
                               {"cards": (3.0, 3.0), "shots": (20.0, 6.0), "fouls": th["exp_fouls"][1] + 1})
        for t in ("balanced", "open", "nervous", "shot_dominance", "foul_heavy"):
            self.assertIn(t, tags)
        self.assertIn("clear_favourite", select.patterns([.7, .2, .1], None, {}))


class DerivedRates(unittest.TestCase):
    def test_competition_without_frozen_rates_learns_goal_and_1x2_rates_from_its_results(self):
        self.assertIsNone(select.derived_rates([(1, 0)] * (select.DERIVED_MIN - 1)))
        scores = [(3, 1)] * 30 + [(1, 1)] * 10
        rates = select.derived_rates(scores)
        mean = sum(r["goals_over_2.5"] for r in select.PARAMS["base_rates"].values()) / 6
        expected = (30 + select.DERIVED_PRIOR * mean) / (40 + select.DERIVED_PRIOR)
        self.assertAlmostEqual(rates["goals_over_2.5"], expected)
        self.assertGreater(rates["home"], select.PARAMS["base_rates"]["SA"]["home"])
        self.assertFalse(any(k for k in rates if "corners" in k or "cards" in k or "shots" in k))
        probs = {"home": .40, "draw": .27, "away": .33, "btts": .48, "goals_over_2.5": .45}
        self.assertIsNone(select.choose("CL", probs))
        out = select.choose("CL", probs, rates)
        self.assertIn(out["chosen"]["family"], {"1X2", "BTTS", "Over/Under gol", "Gol squadra"})
        # A league with frozen rates keeps them.
        self.assertEqual(select.choose("SA", probs, rates), select.choose("SA", probs))

    def test_selection_marks_derived_rates_and_needs_enough_results(self):
        fixture = {"competition": "CL"}
        extra = {"goals": {"btts": .48, "goals_over_2.5": .45}}
        one = {"home": .40, "draw": .27, "away": .33}
        game = lambda i: {"competition": "CL", "score": [2, 1], "final_at": (T - timedelta(days=i + 1)).isoformat()}
        out = model.selection(fixture, extra, one, [.40, .27, .33], {}, [game(i) for i in range(12)], T, stamp)
        self.assertEqual(out["base_rates"], {"source": "competition_results", "results": 12})
        self.assertIsNotNone(out["chosen"])
        later = [{**game(0), "final_at": (T + timedelta(days=1)).isoformat()}] * 12
        self.assertIsNone(model.selection(fixture, extra, one, [.40, .27, .33], {}, later, T, stamp)["chosen"])


class Price(unittest.TestCase):
    def ranked(self, key="home", side="yes", p=.6, extra=None):
        probs = {(key, side): p, (key, "no" if side == "yes" else "yes"): 1 - p, **(extra or {})}
        return {"chosen": {"key": key, "side": side, "probability": p}, "probabilities": probs}

    def test_play_only_when_odds_beat_fair_price_plus_margin(self):
        quote = {"odds": 1.9, "bookmaker": "b1", "provider": "x"}
        out = select.price_check(self.ranked(), {("home", "yes"): quote})
        self.assertEqual(out["verdict"], "play")
        self.assertAlmostEqual(out["min_odds"], (1 / .6) * 1.07)
        low = select.price_check(self.ranked(), {("home", "yes"): {**quote, "odds": 1.7}})
        self.assertEqual(low["verdict"], "no_value")
        self.assertEqual(select.price_check(self.ranked(), {})["verdict"], "no_price")

    def test_short_prices_need_the_floor(self):
        out = select.price_check(self.ranked(p=.9), {("home", "yes"): {"odds": 1.25, "bookmaker": "b", "provider": "x"}})
        self.assertEqual(out["min_odds"], 1.30)
        self.assertEqual(out["verdict"], "no_value")  # 1.25 beats 1/0.9 x 1.07 but not the floor.

    def test_value_on_another_priced_outcome_is_reported(self):
        ranked = self.ranked(key="corners_over_9.5", p=.7, extra={("goals_over_2.5", "yes"): .6, ("goals_over_2.5", "no"): .4})
        prices = {("goals_over_2.5", "yes"): {"odds": 2.0, "bookmaker": "b", "provider": "x"},
                  ("goals_over_2.5", "no"): {"odds": 1.8, "bookmaker": "b", "provider": "x"}}
        out = select.price_check(ranked, prices)
        self.assertEqual(out["verdict"], "no_price")
        self.assertEqual((out["value_alternative"]["key"], out["value_alternative"]["side"]), ("goals_over_2.5", "yes"))

    def test_best_prices_use_each_books_latest_recent_quote(self):
        f = {"match_id": "m"}

        def q(book, prices, minutes, market="1X2_FT"):
            return {"match_id": "m", "provider": "p", "bookmaker": book, "market": market, "decimal": prices,
                    "observed_at": (T - timedelta(minutes=minutes)).isoformat()}
        rows = [q("a", [2.0, 3.4, 3.8], 30), q("a", [1.9, 3.5, 4.0], 10), q("b", [1.95, 3.3, 3.9], 20),
                q("c", [2.5, 3.0, 3.0], 60 * 7), q("a", [1.8, 2.0], 5, "OU25_FT")]
        best = model.best_prices(rows, f, T, stamp)
        self.assertEqual(best[("home", "yes")]["odds"], 1.95)
        self.assertEqual(best[("away", "yes")]["odds"], 4.0)
        self.assertEqual(best[("goals_over_2.5", "no")]["odds"], 2.0)

    def test_exchange_prices_are_net_of_commission(self):
        f = {"match_id": "m"}
        at = (T - timedelta(minutes=10)).isoformat()
        rows = [{"match_id": "m", "provider": "p", "bookmaker": "bfe", "market": "1X2_FT",
                 "decimal": [4.8, 3.9, 1.90], "observed_at": at},
                {"match_id": "m", "provider": "p", "bookmaker": "b365", "market": "1X2_FT",
                 "decimal": [5.0, 3.9, 1.80], "observed_at": at}]
        best = model.best_prices(rows, f, T, stamp)
        self.assertAlmostEqual(best[("away", "yes")]["odds"], 1 + 0.90 * 0.95)
        self.assertEqual(best[("away", "yes")]["bookmaker"], "bfe")
        rows[0]["decimal"] = [4.8, 4.1, 1.84]  # 1.798 net: the bookmaker's 1.80 is the better price
        self.assertEqual(model.best_prices(rows, f, T, stamp)[("away", "yes")]["bookmaker"], "b365")
        self.assertEqual(best[("draw", "yes")]["bookmaker"], "b365")  # 3.9 beats 1 + 2.9 x 0.95

    def test_shin_moves_margin_off_the_longshot(self):
        prop = [x / sum(1 / y for y in (5.0, 3.9, 1.8)) for x in (1 / 5.0, 1 / 3.9, 1 / 1.8)]
        sh = model.shin([5.0, 3.9, 1.8])
        self.assertAlmostEqual(sum(sh), 1.0)
        self.assertLess(sh[0], prop[0])
        self.assertGreater(sh[2], prop[2])
        self.assertEqual(model.shin([2.0, 4.0, 4.0]), (0.5, 0.25, 0.25))  # no margin: unchanged


class Settle(unittest.TestCase):
    def test_chosen_market_and_play_are_settled(self):
        extra = {"selection": {"chosen": {"key": "home", "side": "no", "family": "1X2"}, "strong": True,
                               "price": {"verdict": "no_price", "value_alternative":
                                         {"key": "goals_over_2.5", "side": "yes", "odds": 2.1}}}}
        out = ff_daily.selection_outcome(extra, (1, 1), [])
        self.assertTrue(out["hit"])
        self.assertAlmostEqual(out["alternative_return"], -1.0)
        extra["selection"]["price"] = {"verdict": "play", "odds": 1.8}
        self.assertAlmostEqual(ff_daily.selection_outcome(extra, (1, 1), [])["play_return"], .8)
        corners = {"selection": {"chosen": {"key": "corners_over_9.5", "side": "yes", "family": "Angoli"}, "strong": False}}
        self.assertIsNone(ff_daily.selection_outcome(corners, (1, 1), []))  # No settled corner count.
        tactical = [{"metrics": {"corners": [6, 5]}}]
        self.assertTrue(ff_daily.selection_outcome(corners, (1, 1), tactical)["hit"])
        summary = ff_daily.selection_summary([{"selection": out} for out in
                                              [ff_daily.selection_outcome(extra, (1, 1), [])]])
        self.assertEqual((summary["settled"], summary["plays"]), (1, 1))


class PageText(unittest.TestCase):
    def test_side_labels(self):
        self.assertEqual(page.side_label("home", "no"), "X2")
        self.assertEqual(page.side_label("btts", "no"), "No goal")
        self.assertEqual(page.side_label("shots_over_24.5", "no"), "Under 24.5 tiri totali partita")
        self.assertEqual(page.side_label("home_sot_over_3.5", "yes"), "Casa over 3.5 tiri in porta")

    def test_selection_lines_say_when_not_to_play(self):
        sel = {"chosen": {"key": "home", "side": "yes", "probability": .9, "base_rate": .45, "family": "1X2"},
               "strong": True, "alternatives": [], "patterns": ["clear_favourite"],
               "price": {"verdict": "no_value", "odds": 1.12, "bookmaker": "b1", "min_odds": 1.30}}
        text = "\n".join(page.selection_lines(sel))
        self.assertIn("favorito netto", text)
        self.assertIn("lettura forte", text)
        self.assertIn("Solo pronostico, nessuna giocata", text)
        sel["strong"] = False
        sel["price"] = {"verdict": "no_price", "min_odds": 1.30}
        text = "\n".join(page.selection_lines(sel))
        self.assertIn("poco leggibile", text)
        self.assertIn("non presente nei feed", text)



class AlternativesAboveBase(unittest.TestCase):
    def test_alternatives_put_sides_above_their_base_first(self):
        rates = dict(select.PARAMS["base_rates"]["SA"])
        out = select.choose("SA", {"draw": .30, "home": .62, "goals_over_2.5": .40, "btts": .60})
        alts = out["alternatives"]
        self.assertTrue(all(a["probability"] >= a["base_rate"] for a in alts[:1]))
        firsts = [a["probability"] >= a["base_rate"] for a in alts]
        self.assertEqual(firsts, sorted(firsts, reverse=True))

if __name__ == "__main__":
    unittest.main()


class ContinuousCalibration(unittest.TestCase):
    TABLES = {"k": [None, .2, .3, .25, .5, .6, .7, .8, .9, None]}

    def test_decile_centres_match_the_monotone_table_and_values_between_are_linear(self):
        self.assertAlmostEqual(select.calibrated("k", .15, self.TABLES), .2)
        self.assertAlmostEqual(select.calibrated("k", .25, self.TABLES), .275)  # .3/.25 pooled.
        self.assertAlmostEqual(select.calibrated("k", .45, self.TABLES), .5)
        self.assertAlmostEqual(select.calibrated("k", .50, self.TABLES), .55)
        self.assertNotEqual(select.calibrated("k", .51, self.TABLES), select.calibrated("k", .58, self.TABLES))

    def test_missing_decile_and_unknown_market_keep_the_raw_probability(self):
        self.assertEqual(select.calibrated("k", .05, self.TABLES), .05)
        self.assertEqual(select.calibrated("k", .95, self.TABLES), .95)
        self.assertEqual(select.calibrated("other", .42, self.TABLES), .42)

    def test_monotone(self):
        self.assertEqual(select.monotone([.1, None, .4, .3, .5]), [.1, None, .35, .35, .5])


class LiveRecalibration(unittest.TestCase):
    RECAL = {"version": "t", "a": 0.1, "b": 0.7, "family_shift": {"1X2": -0.5}}

    def test_identity_without_recalibration(self):
        self.assertAlmostEqual(select.recalibrate(0.7, "Tiri", {"a": 0.0, "b": 1.0}), 0.7)

    def test_shrinks_and_applies_family_shift(self):
        p = select.recalibrate(0.75, "Tiri", self.RECAL)
        self.assertLess(p, 0.75)
        self.assertLess(select.recalibrate(0.75, "1X2", self.RECAL), p)

    def test_choose_keeps_ranking_and_records_raw(self):
        probs = {"home": 0.62, "draw": 0.2, "away": 0.18, "goals_over_2.5": 0.55}
        plain = select.choose("SA", probs, recalibration={"version": "id", "a": 0.0, "b": 1.0})
        recal = select.choose("SA", probs, recalibration=self.RECAL)
        self.assertEqual((plain["chosen"]["key"], plain["chosen"]["side"]), (recal["chosen"]["key"], recal["chosen"]["side"]))
        self.assertAlmostEqual(recal["chosen"]["raw_probability"], plain["chosen"]["probability"])
        expected = plain["chosen"]["probability"] if recal["chosen"]["family"] in select.NO_RECAL else \
            select.recalibrate(plain["chosen"]["probability"], recal["chosen"]["family"], self.RECAL)
        self.assertAlmostEqual(recal["chosen"]["probability"], expected)
        self.assertEqual(recal["recalibration"], "t")

    def test_1x2_read_from_the_price_is_not_recalibrated(self):
        probs = {"home": 0.2055, "draw": 0.2531, "away": 0.5414, "goals_over_2.5": 0.5}
        out = select.choose("PL", probs, recalibration=self.RECAL)
        for r in [out["chosen"]] + out["alternatives"]:
            if r["family"] in select.NO_RECAL:
                self.assertAlmostEqual(r["probability"], r["raw_probability"])


class CountV4(unittest.TestCase):
    LEAGUE = {"shots": (14, 11), "sot": (4.8, 4.0), "corners": (5.4, 4.3), "cards": (1.9, 2.1)}

    def means(self, kind, fair=(.45, .27, .28), over=.52, **change):
        form = {f: (1.0, 1.0, 1.0, 1.0) for f in select.FORM_FIELDS}
        form.update(change)
        league = self.LEAGUE[kind]
        return select.expected_v4(kind, league, league, fair, over, form)

    def test_average_match_stays_near_the_league(self):
        for kind, league in self.LEAGUE.items():
            self.assertLess(abs(sum(self.means(kind)) - sum(league)) / sum(league), .08, kind)

    def test_price_and_form_move_the_mean(self):
        self.assertGreater(sum(self.means("sot", over=.65)), sum(self.means("sot", over=.40)))
        self.assertGreater(self.means("shots", fair=(.7, .18, .12))[0], self.means("shots", fair=(.2, .25, .55))[0])
        self.assertGreater(self.means("shots", shots=(1.3, 1.0, 1.0, 1.0))[0], self.means("shots")[0])
        self.assertGreater(self.means("shots", shots=(1.0, 1.3, 1.0, 1.0))[1], self.means("shots")[1])  # Home side concedes.

    def test_lines_hold_the_expected_count(self):
        p = select.probabilities_v4("shots", 16.4, 13.2)  # 29.6 expected: the lines used to stop at 26.5.
        self.assertGreater(p["shots_over_26.5"], .5)
        self.assertLess(p["shots_over_31.5"], .5)
        self.assertTrue(all(p[f"shots_over_{n}.5"] > p[f"shots_over_{n + 1}.5"] for n in range(16, 37)))

    def test_v4_reads_are_shown_as_they_are(self):
        self.assertEqual(select.count_kind("home_sot_over_4.5"), "sot")
        self.assertIsNone(select.count_kind("home_over_1.5"))
        probs = {"home_sot_over_4.5": .25}
        self.assertEqual(select.calibrated_all(probs, direct={"sot"})["home_sot_over_4.5"], .25)
        out = select.choose("PL", probs, direct={"sot"})
        self.assertEqual(out["chosen"]["probability"], .75)
        self.assertNotEqual(select.choose("PL", probs)["chosen"]["probability"], .75)

    def test_checked_bands_landed_as_stated(self):
        for kind, model in select.PARAMS["count_v4"]["models"].items():
            for band in model["checked"]["tot"] + model["checked"]["sq"]:
                self.assertLess(abs(band[0] - band[1]), .015, kind)


class Prudent(unittest.TestCase):
    def test_less_predictable_markets_lose_more(self):
        at70 = {k: select.prudent(k, .70) for k in ("home", "goals_over_2.5", "sot_over_7.5", "corners_over_7.5")}
        self.assertAlmostEqual(at70["home"], .67)
        self.assertAlmostEqual(at70["corners_over_7.5"], .63)
        self.assertGreater(at70["goals_over_2.5"], at70["sot_over_7.5"])
        self.assertGreater(at70["sot_over_7.5"], at70["corners_over_7.5"])
        for g in select.PARAMS["prudence"]["groups"].values():
            self.assertGreaterEqual(g["points"] + .5, g["error"] + g["predictability"])

    def test_order_kept_and_calculated_figure_still_stored(self):
        self.assertLess(select.prudent("sot_over_6.5", .70), select.prudent("sot_over_6.5", .75))
        c = select.choose("PL", {"home": .20, "draw": .30, "away": .50, "away_multigol_1-3": .74})["chosen"]
        self.assertGreater(c["probability"], .73)
        self.assertLess(c["prudent"], c["probability"])

    def test_minimum_odds_cover_both_margins(self):
        self.assertAlmostEqual(select.min_odds("home", .72), 1.07 / .72)
        self.assertAlmostEqual(select.min_odds("corners_over_9.5", .60), 1 / select.prudent("corners_over_9.5", .60))


class Audit20261214(unittest.TestCase):
    """Hull-Tottenham 14/12: X2 shown 83% and the 2 'played' at 1.84 from a 54% price."""
    PROBS = {"home": 0.2055, "draw": 0.2531, "away": 0.5414, "goals_over_2.5": 0.4987}

    def test_league_price_markets_keep_the_price_count_markets_keep_tables(self):
        for k in ("home", "draw", "away", "goals_over_2.5", "btts", "home_over_1.5", "multigol_2-4"):
            self.assertEqual(select.calibrated(k, 0.37), 0.37)
        self.assertNotEqual(select.calibrated("home_sot_over_4.5", 0.37), 0.37)

    def test_1x2_sides_sum_to_one_and_double_chance_is_coherent(self):
        out = select.choose("PL", self.PROBS)
        sides = out["probabilities"]
        self.assertAlmostEqual(sum(sides[(k, "yes")] for k in ("home", "draw", "away")), 1.0)
        self.assertAlmostEqual(sides[("home", "no")], sides[("draw", "yes")] + sides[("away", "yes")])

    def test_cup_tables_are_normalised_too(self):
        tables = {"home": [.1] * 10, "draw": [.3] * 10, "away": [.9] * 10}
        cal = select.calibrated_all({"home": .3, "draw": .3, "away": .4}, tables)
        self.assertAlmostEqual(cal["home"] + cal["draw"] + cal["away"], 1.0)

    def test_extremes_run_to_zero_and_one_not_flat(self):
        tables = {"x": [0.085, .2, .3, .4, .5, .6, .7, .8, .85, .9]}
        self.assertAlmostEqual(select.calibrated("x", 0.02, tables), 0.085 * 0.02 / 0.05)
        self.assertLess(select.calibrated("x", 0.01, tables), select.calibrated("x", 0.04, tables))
        self.assertGreater(select.calibrated("x", 0.99, tables), select.calibrated("x", 0.96, tables))

    def test_no_play_on_the_price_itself(self):
        out = select.choose("PL", self.PROBS)
        prices = {("away", "yes"): {"odds": 1.84, "bookmaker": "b", "provider": "p"},
                  ("home", "no"): {"odds": 1.2553, "bookmaker": "b", "provider": "p"}}
        check = select.price_check(out, prices)
        self.assertNotEqual(check["verdict"], "play")
        self.assertIsNone(check["value_alternative"])
