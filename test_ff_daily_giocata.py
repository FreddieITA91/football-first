import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import ff_daily_giocata as giocata
import ff_notify as notify

NOW = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)


def forecast(mid, hours, key="home", side="yes", p=0.75, strong=True, fam="1X2", alts=()):
    ko = (NOW + timedelta(hours=hours)).isoformat()
    return {"match_id": mid, "kickoff": ko, "competition": "SA",
            "markets": {"selection": {"strong": strong, "alternatives": list(alts),
                                      "chosen": {"key": key, "side": side, "probability": p, "family": fam}}}}


def quote(mid, book, prices, market="1X2_FT", hours=-1, provider="football-data-co-uk"):
    return {"match_id": mid, "bookmaker": book, "provider": provider, "market": market, "decimal": prices,
            "observed_at": (NOW + timedelta(hours=hours)).isoformat()}


class Giocata(unittest.TestCase):
    def test_bet365_first_then_best_book_then_average(self):
        rows = [quote("a", "b365", [1.40, 4.5, 8.0]), quote("a", "bw", [1.45, 4.4, 7.5]),
                quote("a", "bsd-consensus", [1.42, 4.4, 7.8], provider="bzzoiro-sports-data")]
        q = giocata.quotes(rows, "a", NOW)
        self.assertEqual(giocata.price_of(q[("home", "yes")]), (1.40, "bet365"))
        q = giocata.quotes(rows[1:], "a", NOW)
        self.assertEqual(giocata.price_of(q[("home", "yes")]), (1.45, "bw"))
        q = giocata.quotes(rows[2:], "a", NOW)
        self.assertEqual(giocata.price_of(q[("home", "yes")]), (1.42, "media bookmaker"))
        self.assertEqual(giocata.quotes([quote("a", "b365", [1.4, 4.5, 8.0], hours=-40)], "a", NOW), {})  # Too old.
        self.assertEqual(giocata.quotes([quote("a", "b365", [1.4, 4.5, 8.0], hours=1)], "a", NOW), {})  # Future.

    def test_legs_are_strong_picks_above_threshold_with_a_price(self):
        fc = [forecast("a", 3), forecast("b", 3, strong=False), forecast("c", 3, p=0.6), forecast("d", -1),
              forecast("e", 3, key="away_sot_over_3.5", fam="Tiri in porta"),
              forecast("f", 3, p=0.6, alts=[{"key": "goals_over_2.5", "side": "no", "probability": 0.72,
                                             "family": "Over/Under gol"}])]
        rows = [quote(m, "b365", [1.5, 4.0, 6.0]) for m in "abcdef"] + [quote("f", "b365", [2.1, 1.75], "OU25_FT")]
        legs = giocata.legs(fc, rows, NOW)
        self.assertEqual([(x["match_id"], x["key"], x["main"]) for x in legs],
                         [("a", "home", True), ("f", "goals_over_2.5", False)])  # No price for e; c, b, d left out.
        self.assertEqual(legs[1]["odds"], 1.75)

    def test_bet_needs_probability_and_odds_and_stakes_by_risk(self):
        leg = lambda m, p, o: {"match_id": m, "kickoff": NOW.isoformat(), "p": p, "odds": o, "key": "home", "side": "yes"}
        bet, why, _ = giocata.choose([leg("a", 0.80, 1.20), leg("b", 0.78, 1.25)], 100)
        self.assertEqual(bet["kind"], "multipla (2)")  # Each single pays under 1.40.
        self.assertAlmostEqual(bet["odds"], 1.5, places=3)
        self.assertEqual((bet["risk"], bet["stake"], bet["value"]), ("medio", 1.0, False))
        bet, _, _ = giocata.choose([leg("a", 0.75, 1.45)], 100)
        self.assertEqual((bet["kind"], bet["risk"], bet["stake"], bet["value"]), ("singola", "basso", 3.0, True))
        bet, why, seen = giocata.choose([leg("a", 0.9, 1.11)], 100)
        self.assertIsNone(bet)
        self.assertIn("1.30", why)
        self.assertEqual(seen["odds"], 1.11)
        self.assertEqual(giocata.choose([], 100)[0], None)
        bet, _, _ = giocata.choose([leg("a", 0.75, 1.45)], 20)
        self.assertEqual(bet["stake"], 1.0)  # At most 5% of the bankroll.

    def test_most_likely_bet_and_fallbacks_on_thin_days(self):
        leg = lambda m, p, o: {"match_id": m, "kickoff": NOW.isoformat(), "p": p, "odds": o, "key": "home", "side": "yes"}
        bet, _, _ = giocata.choose([leg("a", 0.72, 1.45), leg("b", 0.60, 1.90)], 100)
        self.assertEqual((bet["kind"], bet["p"], bet["note"]), ("singola", 0.72, None))  # Most likely, not best value.
        bet, _, _ = giocata.choose([leg("a", 0.69, 1.39), leg("b", 0.78, 1.17)], 100)
        self.assertEqual((bet["kind"], bet["odds"]), ("singola", 1.39))  # 22/12/26: 1.39 single beats a 54% double.
        self.assertIn("1.40", bet["note"])
        bet, _, _ = giocata.choose([leg("a", 0.70, 1.22), leg("b", 0.70, 1.21)], 100)
        self.assertEqual((bet["kind"], bet["risk"]), ("multipla (2)", "alto"))
        self.assertIn("55%", bet["note"])

    def test_thin_day_widens_to_every_pick_above_threshold(self):
        fc = [forecast("a", 3, strong=False), forecast("b", 3, strong=False)]
        rows = [quote(m, "b365", [1.5, 4.0, 6.0]) for m in "ab"]
        entry = giocata.build_day(giocata.rome_day(fc[0]["kickoff"]), fc, rows, NOW, {}, {})
        self.assertEqual((entry["pool"], entry["kind"]), ("sopra soglia", "singola"))

    def test_alternative_is_saved_with_the_leg_and_tracked(self):
        f = forecast("a", 3, p=0.69)
        f["markets"]["combos"] = {"combo_1x_mg1-4": {"label": "1X + multigol 1-4", "p": 0.6946, "min_odds": 1.48},
                                  "home_multigol_1-3": {"label": "Casa multigol 1-3", "p": 0.7307, "min_odds": 1.41}}
        leg = giocata.legs([f], [quote("a", "b365", [1.39, 4.6, 7.3])], NOW)[0]
        self.assertEqual((leg["alt"]["key"], leg["alt"]["min_odds"]), ("home_multigol_1-3", 1.41))
        e = {"legs": [leg], "stake": 1.0, "odds": 1.39}
        st = giocata.settle(e, {"a": {"score": [4, 0]}})
        self.assertEqual((st["hits"], st["alt_hits"]), ([1], [0]))  # The bet won, the alternative (1-3 home goals) did not.
        t = giocata.alt_track({"d": e}, {"a": {"score": [4, 0]}})
        self.assertEqual((t["n"], t["leg_hit"], t["alt_hit"], t["alt_p"]), (1, 1.0, 0.0, 0.731))
        self.assertEqual(giocata.alt_track({"d": e}, {})["n"], 0)
        self.assertIsNone(giocata.alternative(f["markets"]["combos"], 0.75))

    def test_settles_and_moves_the_bankroll(self):
        e = {"legs": [{"match_id": "a", "key": "home", "side": "yes"}, {"match_id": "b", "key": "goals_over_2.5", "side": "no"}],
             "stake": 2.0, "odds": 1.8}
        res = {"a": {"score": [2, 0]}, "b": {"score": [1, 1]}}
        self.assertEqual(giocata.settle(e, res), {"status": "won", "profit": 1.6, "hits": [1, 1], "alt_hits": [None, None]})
        self.assertEqual(giocata.settle(e, {"a": {"score": [0, 1]}})["status"], "lost")
        self.assertEqual(giocata.settle(e, {"a": {"score": [1, 0]}})["status"], "pending")
        days = {"2026-12-19": e, "2026-12-20": {**e, "stake": 1.0}, "2026-12-21": {"legs": []}}
        self.assertEqual(giocata.bankroll(days, {"a": {"score": [2, 0]}, "b": {"score": [3, 1]}}), 97.0)
        self.assertEqual(giocata.bankroll(days, res, before="2026-12-20"), 101.6)

    def test_update_builds_today_rebuilds_past_days_and_locks_at_kickoff(self):
        fc = [forecast("a", 3), forecast("b", 5, key="away", p=0.74), forecast("old", -30)]
        rows = [quote("a", "b365", [1.25, 5.0, 9.0]), quote("b", "b365", [8.0, 5.0, 1.3]),
                quote("old", "b365", [1.5, 4.0, 6.0], hours=-33)]
        with tempfile.TemporaryDirectory() as d:
            e = giocata.update(d, NOW, store=(fc, rows, {}))
            self.assertEqual([x["match_id"] for x in e["legs"]], ["a", "b"])
            saved = json.loads(Path(d, giocata.FILE).read_text(encoding="utf-8"))
            past = saved["days"]["2026-12-20"]
            self.assertTrue(past["rebuilt"])
            self.assertEqual(past["legs"][0]["match_id"], "old")
            later = NOW + timedelta(hours=4)  # Leg "a" has started: the bet no longer changes.
            changed = [forecast("a", 3), forecast("b", 5, key="away", p=0.5)]
            self.assertEqual(giocata.update(d, later, store=(changed, rows, {}))["legs"], e["legs"])
            fresh = Path(d, "other")
            fresh.mkdir()
            self.assertEqual(giocata.update(fresh, NOW, store=(changed, rows, {}))["legs"], [])

    def test_evening_report_shows_the_bet_and_bankroll(self):
        rows = [{"id": "x", "date": "2026-12-10", "time": "20:45", "home": "Milan", "away": "Inter", "competition": "SA",
                 "origin": "live", "pick": "1", "pick_p": .75, "hit": 1, "score_ft": "2-0"}]
        new = {"rows": rows, "giocata": {"days": [{"day": "2026-12-10", "legs": [{}], "kind": "singola", "odds": 1.45,
                                                   "stake": 2.0, "status": "won", "profit": 0.9, "bankroll": 100.9}]}}
        text = notify.report(new, "2026-12-10")
        self.assertIn("🎯 giocata del giorno (singola, quota 1.45, 2 u): vinta +0.90 u · capitale 100.90 u", text)
        new["giocata"]["days"][0]["legs"] = [{"alt": {"label": "Casa multigol 1-3", "p": 0.73, "hit": 0}}]
        self.assertIn("🧩 alternativa Casa multigol 1-3 (73%): non presa ❌", notify.report(new, "2026-12-10"))


if __name__ == "__main__":
    unittest.main()
