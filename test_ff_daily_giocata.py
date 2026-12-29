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

    def test_one_candidate_per_match_straight_wins_first(self):
        fc = [forecast("a", 3), forecast("c", 3, p=0.58), forecast("d", -1),
              forecast("e", 3, key="away_sot_over_3.5", fam="Tiri in porta"),
              forecast("f", 3, p=0.55, alts=[{"key": "goals_over_2.5", "side": "no", "probability": 0.72,
                                              "family": "Over/Under gol"}]),
              forecast("g", 3, key="away", side="no", p=0.80)]
        fc[-1]["profiles"] = {"market": {"home": 0.62, "draw": 0.2, "away": 0.18}}
        rows = [quote(m, "b365", [1.5, 4.0, 6.0]) for m in "acdefg"] + [quote("f", "b365", [2.1, 1.75], "OU25_FT")]
        legs = giocata.legs(fc, rows, NOW)
        self.assertEqual([(x["match_id"], x["key"], x["side"], x["main"], x["tier"]) for x in legs],
                         [("a", "home", "yes", True, 0), ("f", "goals_over_2.5", "no", False, 2),
                          ("g", "home", "yes", False, 0)])  # e has no price, c is under 60%, d has started.

    def test_always_a_single_from_the_first_tier(self):
        def leg(m, p, o, t):
            return {"match_id": m, "kickoff": NOW.isoformat(), "p": p, "odds": o, "key": "home", "side": "yes",
                    "tier": t, "ev": p * o - 1}
        bet, why = giocata.choose([leg("a", 0.80, 1.20, 1), leg("b", 0.66, 1.45, 0), leg("c", 0.62, 1.60, 0)], 100)
        self.assertEqual((bet["kind"], bet["legs"][0]["match_id"], bet["stake"], bet["note"]), ("singola", "b", 1.0, None))
        bet, _ = giocata.choose([leg("a", 0.80, 1.20, 1), leg("b", 0.82, 1.32, 2)], 100)
        self.assertEqual(bet["legs"][0]["match_id"], "a")
        self.assertIn("1.40", bet["note"])
        self.assertEqual(giocata.choose([], 100)[0], None)
        self.assertEqual(giocata.choose([leg("a", 0.7, 1.45, 0)], 12)[0]["stake"], 0.5)  # At most 5% of the bankroll.
        self.assertEqual(giocata.tier("home", "yes", 0.65, 1.35), None)
        self.assertEqual(giocata.tier("away", "no", 0.75, 1.25), None)  # A double chance under 1.30.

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
            self.assertEqual([x["match_id"] for x in e["legs"]], ["a"])
            saved = json.loads(Path(d, giocata.FILE).read_text(encoding="utf-8"))
            past = saved["days"]["2026-12-20"]
            self.assertTrue(past["rebuilt"])
            self.assertEqual(past["legs"][0]["match_id"], "old")
            later = NOW + timedelta(hours=4)  # Leg "a" has started: the bet no longer changes.
            changed = [forecast("a", 3), forecast("b", 5, key="away", p=0.5)]
            self.assertEqual(giocata.update(d, later, store=(changed, rows, {}))["legs"], e["legs"])
            fresh = Path(d, "other")
            fresh.mkdir()
            self.assertEqual(giocata.update(fresh, NOW, store=([forecast("a", 3, p=0.5)], rows, {}))["legs"], [])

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
