from datetime import timedelta
import gzip
import hashlib
import json
from urllib.parse import parse_qs, urlsplit
import unittest

import ff_daily_autonomous as auto
import ff_daily_bsd as bsd
import test_ff_daily_autonomous
from test_ff_daily import T, dt
from test_ff_daily_schedule import Folder


def event(eid, kickoff, home, away, league=4, status="notstarted"):
    return {"id": eid, "league_id": league, "season_id": 9, "home_team_id": home, "home_team": f"T{home}",
            "away_team_id": away, "away_team": f"T{away}", "event_date": dt(kickoff), "status": status}


def side(team, n=11):
    return {"team_id": team, "team_name": f"T{team}", "formation": "4-3-3", "confidence": None,
            "players": [{"id": team * 100 + i, "name": f"P{team}-{i}", "short_name": "", "position": "M",
                         "jersey_number": i, "ai_score": None} for i in range(n)],
            "substitutes": []}


UNAVAILABLE = {"home": [{"id": 7, "name": "Rossi", "short_name": "", "status": "suspended", "reason": "Red card"}],
               "away": [{"id": 8, "name": "Bianchi", "short_name": "", "status": "doubtful",
                         "reason": "Knee Injury"}]}


class Bsd(Folder):
    KICK = T + timedelta(hours=8)  # 19:00 Rome on 3 December.

    def setUp(self):
        super().setUp()
        self.past = [("fd-901", T - timedelta(days=21), "fd-1", "fd-2", 1001, 10, 20),
                     ("fd-902", T - timedelta(days=14), "fd-3", "fd-1", 1002, 30, 10),
                     ("fd-903", T - timedelta(days=7), "fd-2", "fd-3", 1003, 20, 30),
                     ("fd-904", T - timedelta(days=4), "fd-1", "fd-3", 1004, 10, 30),
                     ("fd-905", T - timedelta(days=2), "fd-2", "fd-1", 1005, 20, 10),
                     ("fd-906", T - timedelta(days=1), "fd-3", "fd-2", 1006, 30, 20)]
        db = self.db()
        for mid, kick, home, away, *_ in self.past:
            body = {"match_id": mid, "competition": "SA", "home": home, "away": away, "kickoff": dt(kick),
                    "provider": "football-data-org"}
            db.execute("INSERT INTO evidence VALUES ('result',?,?,?,?,?)",
                       (mid, "football-data-org", dt(kick), mid, json.dumps(body)))
        db.commit()
        db.close()
        self.calendar = [{"match_id": "fd-100", "competition": "SA", "season": "2026", "home": "fd-1",
                          "away": "fd-2", "kickoff": dt(self.KICK), "status": "SCHEDULED"}]
        self.calls, self.now = [], T
        self.lineups = {"event_id": 500, "lineup_status": "predicted", "beta": True,
                        "lineups": {"home": side(10), "away": side(20)}, "unavailable_players": UNAVAILABLE,
                        "updated_at": dt(T)}
        self.override = None

    def fetch(self, url, token):
        parts = urlsplit(url)
        self.assertEqual(parts.netloc, "sports.bzzoiro.com")
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.calls.append((parts.path, query))
        if parts.path == "/api/v2/events/" and query.get("status") == "finished":
            body = {"count": 6, "next": None, "previous": None,
                    "results": [event(api, kick, h, a, status="finished") for _, kick, _, _, api, h, a in self.past]}
        elif parts.path == "/api/v2/events/":
            body = {"count": 1, "next": None, "previous": None, "results": [event(500, self.KICK, 10, 20)]}
        elif parts.path == "/api/v2/events/500/lineups/":
            body = self.lineups
        elif parts.path == "/api/v2/events/500/odds/":
            body = {"event_id": 500, "odds": {"home_win": 2.1, "draw": 3.3, "away_win": 3.6,
                                              "over_25_goals": 1.9, "under_25_goals": 1.95, "btts_yes": None},
                    "last_update_at": dt(T), "last_change_at": None, "next_update_at": None,
                    "update_interval_seconds": 1800, "update_reason": "pre-match"}
        else:
            raise AssertionError(parts.path)
        return json.dumps(self.override or body).encode()

    def collect(self, plan, token="t" * 40, budget=400):
        return bsd.collect(self.root, {"competitions": ["SA", "PL", "CL"], "daily_budget": budget}, self.calendar,
                           plan, lambda: self.now, token, fetch=self.fetch, sleep=lambda s: None)

    def test_morning_maps_clubs_by_kickoff_and_reads_absences_and_consensus_odds(self):
        rows, status = self.collect({"morning_day": "2026-12-03", "prematch": [], "label": "morning"})
        self.assertEqual(status["status"], "ok")
        state = json.loads((self.root / bsd.STATE).read_text())
        self.assertEqual(state["teams"]["SA"]["map"], {"10": "fd-1", "20": "fd-2", "30": "fd-3"})
        self.assertEqual(state["fixtures"], {"fd-100": 500})
        self.assertEqual([c[0] for c in self.calls], ["/api/v2/events/", "/api/v2/events/",
                                                       "/api/v2/events/500/lineups/", "/api/v2/events/500/odds/"])
        self.assertEqual((self.calls[0][1]["league_id"], self.calls[0][1]["date_from"]), ("4", "2026-12-02"))
        # Predicted lineups are not evidence; the unavailable players are.
        kinds = sorted((n["team"], n["kind"], n.get("player")) for n in rows["news"])
        self.assertEqual(kinds, [("fd-1", "suspension", "bsd-7"), ("fd-2", "injury", "bsd-8")])
        self.assertIn("(in dubbio)", [n for n in rows["news"] if n["team"] == "fd-2"][0]["summary"])
        self.assertEqual(sorted((r["market"], r["bookmaker"]) for r in rows["market"]),
                         [("1X2_FT", "bsd-consensus"), ("OU25_FT", "bsd-consensus")])
        self.assertEqual(rows["market"][0]["decimal"], [2.1, 3.3, 3.6])
        bundle = next((self.root / bsd.RAW).glob("*.gz"))
        self.assertEqual(hashlib.sha256(bundle.read_bytes()).hexdigest(), bundle.stem)
        self.assertEqual(len(json.loads(gzip.decompress(bundle.read_bytes()))), 4)

    def test_prematch_waits_for_the_confirmed_teamsheet_then_reads_odds_once(self):
        self.collect({"morning_day": "2026-12-03", "prematch": [], "label": "morning"})
        self.calls.clear()
        self.now = self.KICK - timedelta(minutes=50)
        plan = {"morning_day": None, "prematch": ["fd-100"], "label": "prematch"}
        rows, _ = self.collect(plan)
        self.assertEqual(([c[0] for c in self.calls], rows["news"]), (["/api/v2/events/500/lineups/"], []))
        self.lineups = {**self.lineups, "lineup_status": "confirmed", "beta": False,
                        "unavailable_players": {"home": UNAVAILABLE["home"],
                                                "away": [{"id": 9, "name": "Verdi", "short_name": "",
                                                          "status": "injured", "reason": "Hamstring"}]}}
        self.calls.clear()
        self.now = self.KICK - timedelta(minutes=40)
        rows, _ = self.collect(plan)
        self.assertEqual([c[0] for c in self.calls], ["/api/v2/events/500/lineups/", "/api/v2/events/500/odds/"])
        lineups = sorted(n["team"] for n in rows["news"] if n["kind"] == "lineup")
        self.assertEqual(lineups, ["fd-1", "fd-2"])
        self.assertTrue(rows["news"][0]["summary"].startswith("Modulo 4-3-3. Titolari: P10-0"))
        # Only the absence that is new since the morning.
        self.assertEqual([n["summary"] for n in rows["news"] if n["kind"] != "lineup"], ["Verdi: Hamstring"])
        self.assertEqual(len(rows["market"]), 2)

    def test_short_teamsheet_is_ignored(self):
        self.lineups = {**self.lineups, "lineup_status": "confirmed",
                        "lineups": {"home": side(10, 10), "away": side(20)}}
        rows, _ = self.collect({"morning_day": "2026-12-03", "prematch": [], "label": "morning"})
        self.assertEqual([n["team"] for n in rows["news"] if n["kind"] == "lineup"], ["fd-2"])

    def test_missing_key_errors_and_budget_never_raise(self):
        self.assertEqual(self.collect({"morning_day": "2026-12-03", "prematch": []}, token=None)[1],
                         {"status": "credential_missing"})
        self.override = {"error": True, "status": 402, "detail": "Paid add-on", "code": "needs_plan"}
        rows, status = self.collect({"morning_day": "2026-12-03", "prematch": []})
        self.assertEqual((status["status"], status["errors"], rows), ("api_error", ["needs_plan"],
                                                                     {"news": [], "market": []}))
        self.override = None
        state = json.loads((self.root / bsd.STATE).read_text())
        state["used"] = 10
        (self.root / bsd.STATE).write_text(json.dumps(state))
        self.calls.clear()
        rows, status = self.collect({"morning_day": "2026-12-03", "prematch": []}, budget=10)
        self.assertEqual((self.calls, status["errors"]), ([], ["budget"]))

    def test_configuration_is_checked(self):
        self.assertEqual(bsd.validate({"competitions": ["SA", "CL"]}), (["SA", "CL"], 400, True))
        for bad in ({"competitions": ["XX"]}, {"competitions": ["SA"], "daily_budget": 9},
                    {"competitions": ["SA"], "odds": "yes"}, {"competitions": ["SA"], "season": 2026}):
            with self.assertRaises(ValueError):
                bsd.validate(bad)
        self.assertFalse(bsd.token_ok("short"))
        self.assertTrue(bsd.token_ok("abc_DEF-123" * 3))


class MarketView(unittest.TestCase):
    FIXTURE = {"match_id": "fd-100", "kickoff": dt(T + timedelta(hours=8))}

    def test_odds_rows_read_every_quoted_goal_market_and_skip_nulls(self):
        from datetime import datetime
        payload = {"odds": {"home_win": 2.1, "draw": 3.3, "away_win": 3.6, "over_15_goals": 1.3, "under_15_goals": 3.4,
                            "over_25_goals": 1.9, "under_25_goals": 1.95, "over_35_goals": None, "under_35_goals": 1.5,
                            "btts_yes": 1.8, "btts_no": 2.0}}
        rows = bsd.odds_rows(payload, "h", self.FIXTURE, 7, datetime.fromisoformat(dt(T)))
        self.assertEqual([r["market"] for r in rows], ["1X2_FT", "OU15_FT", "OU25_FT", "BTTS_FT"])

    def test_market_view_removes_the_margin_and_flags_a_disagreement(self):
        from ff_daily import stamp
        import ff_daily_model as model
        base = {"provider": bsd.PROVIDER, "match_id": "fd-100", "observed_at": dt(T - timedelta(hours=1)),
                "bookmaker": bsd.BOOK, "kickoff": self.FIXTURE["kickoff"]}
        rows = [{**base, "market": "BTTS_FT", "decimal": [1.8, 2.0]},
                {**base, "market": "OU35_FT", "decimal": [1.01, 1.01]},  # Margin far out of bounds: ignored.
                {**base, "market": "BTTS_FT", "decimal": [1.7, 2.1], "observed_at": dt(T - timedelta(hours=7))}]
        view = model.market_view(rows, self.FIXTURE, T, stamp)
        self.assertEqual(set(view), {("btts", "yes"), ("btts", "no")})
        p = (1 / 1.8) / (1 / 1.8 + 1 / 2.0)
        self.assertAlmostEqual(view[("btts", "yes")]["probability"], p)
        chosen = {"key": "btts", "side": "no", "probability": 0.62}
        ranked = {"chosen": chosen, "strong": False, "alternatives": [], "probabilities": {("btts", "no"): 0.62}}
        import ff_daily_select as select
        original = select.choose
        select.choose = lambda *a, **k: ranked
        try:
            sel = model.selection({"match_id": "fd-100", "competition": "SA"}, {"goals": {}}, {"home": .4, "draw": .3, "away": .3},
                                  None, {}, view=view)
        finally:
            select.choose = original
        self.assertAlmostEqual(sel["market_view"]["gap"], 0.62 - (1 - p))
        self.assertTrue(sel["market_view"]["disagree"])


class ConsensusPrice(unittest.TestCase):
    def rows(self, book):
        base = {"provider": bsd.PROVIDER, "match_id": "fd-100", "observed_at": dt(T - timedelta(hours=1)),
                "bookmaker": book, "kickoff": dt(T + timedelta(hours=8))}
        return [{**base, "market": "1X2_FT", "decimal": [2.1, 3.3, 3.6]},
                {**base, "market": "OU25_FT", "decimal": [1.9, 1.95]}]

    def test_one_consensus_quote_is_a_market_but_not_a_playable_price(self):
        from ff_daily import stamp
        import ff_daily_model as model
        fixture = {"match_id": "fd-100"}
        provider, fair, movement, books = model.market(self.rows(bsd.BOOK), fixture, T, stamp)
        self.assertEqual((provider, books, movement), (bsd.PROVIDER, 1, [0.0, 0.0, 0.0]))
        self.assertAlmostEqual(sum(fair), 1)
        self.assertGreater(fair[0], fair[2])
        self.assertIsNotNone(model.market_total(self.rows(bsd.BOOK), fixture, T, stamp))
        self.assertEqual(model.best_prices(self.rows(bsd.BOOK), fixture, T, stamp), {})
        # A single ordinary bookmaker is still not enough.
        self.assertIsNone(model.market(self.rows("bsd-other"), fixture, T, stamp))
        self.assertIsNone(model.market_total(self.rows("bsd-other"), fixture, T, stamp))


class BsdArchive(Folder):
    def test_hosted_checkpoint_keeps_bsd_state_and_bundles(self):
        import ff_github_shadow
        data = gzip.compress(b"[]", mtime=0)
        (self.root / bsd.RAW).mkdir()
        (self.root / bsd.RAW / (hashlib.sha256(data).hexdigest() + ".gz")).write_bytes(data)
        (self.root / bsd.STATE).write_text("{}")
        self.assertEqual(len(list(ff_github_shadow.archive_files(self.root))), 2)


class BsdReview(unittest.TestCase):
    setUp = test_ff_daily_autonomous.Autonomous.setUp
    write = test_ff_daily_autonomous.Autonomous.write
    set_responses = test_ff_daily_autonomous.Autonomous.set_responses

    def policy(self, uses):
        policy = json.loads((self.root / "source-policy.json").read_text())
        policy["sources"].append({"provider": bsd.PROVIDER, "origin_group": bsd.PROVIDER, "uses": uses,
                                  "archive_raw": True, "approved_at": dt(T - timedelta(days=1)),
                                  "review_ref": "synthetic"})
        self.write("source-policy.json", policy)

    def test_bsd_needs_reviewed_news_and_market_use(self):
        config = {**self.config, "bsd": {"competitions": ["SA"]}}
        with self.assertRaises(ValueError):
            auto.reviewed(config, self.root, T)
        self.policy(["news"])
        with self.assertRaises(ValueError):
            auto.reviewed(config, self.root, T)
        auto.reviewed({**self.config, "bsd": {"competitions": ["SA"], "odds": False}}, self.root, T)
        self.policy(["news", "market"])
        policy = json.loads((self.root / "source-policy.json").read_text())
        policy["sources"] = [s for s in policy["sources"] if s["uses"] != ["news"] or s["provider"] != bsd.PROVIDER]
        self.write("source-policy.json", policy)
        _, _, seen = auto.reviewed(config, self.root, T)
        self.assertIn(bsd.PROVIDER, seen)


if __name__ == "__main__":
    unittest.main()
