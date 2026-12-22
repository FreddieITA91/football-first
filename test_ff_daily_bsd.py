from datetime import timedelta
import gzip
import hashlib
import json
from collections import defaultdict
from urllib.parse import parse_qs, urlsplit
import unittest
from unittest.mock import patch

import ff_daily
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
        elif parts.path in ("/api/v2/teams/10/player-stats/", "/api/v2/teams/20/player-stats/"):
            self.assertEqual(query["season_id"], "9")
            body = {"results": [{"player_id": 7, "minutes": 900, "goals": 6, "assists": 2},
                                {"player": {"id": 8}, "minutes": 450, "goals": 0, "assists": 1},
                                {"player_id": 50, "minutes": 1000, "goals": 4, "assists": 0}]}
        elif parts.path == "/api/v2/events/500/odds/":
            body = {"event_id": 500, "odds": {"home_win": 2.1, "draw": 3.3, "away_win": 3.6,
                                              "over_25_goals": 1.9, "under_25_goals": 1.95, "btts_yes": None},
                    "last_update_at": dt(T), "last_change_at": None, "next_update_at": None,
                    "update_interval_seconds": 1800, "update_reason": "pre-match"}
        elif parts.path == "/api/v2/odds/":
            self.assertEqual(("market" in query, query["is_live"]), (False, "false"))  # Every market at once.
            row = lambda line, out, price, m="total_corners": {"event_id": 500, "market": m, "outcome": out,
                                                               "line": line, "decimal_odds": price,
                                                               "bookmaker_slug": "consensus", "is_live": None}
            body = {"next": None, "results": [row(9.5, "over", 1.85), row(9.5, "under", 1.95),
                                              row(10.5, "over", 2.4), row(12.5, "over", 3.1),
                                              row(8.5, "under", "x"),
                                              row(1.5, "over", 1.7, "home_team_total_goals"),
                                              row(1.5, "under", 2.05, "home_team_total_goals"),
                                              row(5.5, "over", 2.2, "away_shots_on_target"),
                                              row(5.5, "under", 1.6, "away_shots_on_target"),
                                              row(4.5, "over", 1.9, "player_shots_on_target"),
                                              row(4.5, "under", 1.9, "player_shots_on_target")]}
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
                                                       "/api/v2/events/500/lineups/",
                                                       "/api/v2/teams/10/player-stats/",
                                                       "/api/v2/teams/20/player-stats/", "/api/v2/events/500/odds/",
                                                       "/api/v2/odds/"])
        self.assertEqual((self.calls[0][1]["league_id"], self.calls[0][1]["date_from"]), ("4", "2026-12-02"))
        # Predicted lineups are not evidence; the unavailable players are.
        kinds = sorted((n["team"], n["kind"], n.get("player")) for n in rows["news"])
        self.assertEqual(kinds, [("fd-1", "suspension", "bsd-7"), ("fd-2", "injury", "bsd-8")])
        self.assertIn("(in dubbio)", [n for n in rows["news"] if n["team"] == "fd-2"][0]["summary"])
        self.assertEqual(sorted((r["market"], r["bookmaker"]) for r in rows["market"]),
                         [("1X2_FT", "bsd-consensus"), ("CORNERS9.5_FT", "bsd-consensus"), ("KEY:away_sot_over_5.5", "bsd-consensus"), ("KEY:home_over_1.5", "bsd-consensus"),
                          ("OU25_FT", "bsd-consensus")])  # Corners: only lines with both sides priced.
        self.assertEqual(next(r for r in rows["market"] if r["market"] == "CORNERS9.5_FT")["decimal"], [1.85, 1.95])
        self.assertEqual(rows["market"][0]["decimal"], [2.1, 3.3, 3.6])
        bundle = next((self.root / bsd.RAW).glob("*.gz"))
        self.assertEqual(hashlib.sha256(bundle.read_bytes()).hexdigest(), bundle.stem)
        self.assertEqual(len(json.loads(gzip.decompress(bundle.read_bytes()))), 7)  # Squad reads and corners.

    def test_absences_are_weighed_with_season_totals_once(self):
        self.collect({"morning_day": "2026-12-03", "prematch": [], "label": "morning"})
        state = json.loads((self.root / bsd.STATE).read_text())
        index = state["absence_index"]["fd-100"]
        self.assertEqual(index["home"]["attack"], round(8 / 10, 3))  # Rossi: 6 + 2 of 10 club goals.
        self.assertEqual(index["home"]["minutes"], round(900 / 1000, 3))
        self.assertEqual(index["away"]["attack"], round(0.5 * 1 / 10, 3))  # Bianchi doubtful: half.
        self.assertEqual(sorted(state["squads"]), ["10", "20"])
        import ff_daily_cup as cup
        self.assertIn("fd-100", cup.load_absences(self.root))

    def test_bookmaker_lines_become_engine_keys(self):
        rows, status = self.collect({"morning_day": "2026-12-03", "prematch": [], "label": "morning"})
        lines = {r["market"]: r["decimal"] for r in rows["market"] if r["market"].startswith("KEY:")}
        self.assertEqual(lines, {"KEY:home_over_1.5": [1.7, 2.05], "KEY:away_sot_over_5.5": [2.2, 1.6]})
        self.assertEqual(status["line_quotes"], 2)
        state = json.loads((self.root / bsd.STATE).read_text())
        self.assertIn("player_shots_on_target", state["odds_catalog"])  # Logged, never priced.
        self.assertEqual((bsd.line_key("total_goals", 3.5), bsd.line_key("home_corners", 4.5),
                          bsd.line_key("team_total_away", 2), bsd.line_key("total_shots_on_target", 8.5)),
                         ("goals_over_3.5", None, None, "sot_over_8.5"))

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
        # Corner prices are read in the morning only (owner 2026-12-20).
        self.assertEqual([c[0] for c in self.calls], ["/api/v2/events/500/lineups/", "/api/v2/events/500/odds/"])
        lineups = sorted(n["team"] for n in rows["news"] if n["kind"] == "lineup")
        self.assertEqual(lineups, ["fd-1", "fd-2"])
        self.assertTrue(rows["news"][0]["summary"].startswith("Modulo 4-3-3. Titolari: P10-0"))
        # Only the absence that is new since the morning.
        self.assertEqual([n["summary"] for n in rows["news"] if n["kind"] != "lineup"], ["Verdi: Hamstring"])
        self.assertEqual(len(rows["market"]), 2)  # 1X2 and over 2.5 (corners: morning only).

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
        self.assertEqual(bsd.validate({"competitions": ["SA"], "cups": ["EL", "CI"]})[0], ["SA"])  # Coppa Italia
        with self.assertRaises(ValueError):
            bsd.validate({"competitions": ["SA"], "cups": ["XXX"]})
        for bad in ({"competitions": ["XX"]}, {"competitions": ["SA"], "daily_budget": 9},
                    {"competitions": ["SA"], "odds": "yes"}, {"competitions": ["SA"], "season": 2026}):
            with self.assertRaises(ValueError):
                bsd.validate(bad)
        self.assertFalse(bsd.token_ok("short"))
        self.assertTrue(bsd.token_ok("abc_DEF-123" * 3))


class BsdCups(Bsd):
    """Europa League calendar and results read from BSD itself."""
    EL_KICK = T + timedelta(hours=9)  # 20:00 Rome on 3 December.

    def setUp(self):
        super().setUp()
        self.el_open = [event(800, self.EL_KICK, 10, 77, league=8)]
        self.el_done = [{**event(790, T - timedelta(days=1), 20, 88, league=8, status="finished"),
                         "home_score": 2, "away_score": 1},
                        {**event(791, T - timedelta(days=1), 30, 99, league=8, status="finished"),
                         "home_score": None, "away_score": None}]

    def fetch(self, url, token):
        parts = urlsplit(url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        if parts.path == "/api/v2/events/" and query.get("league_id") == "8":
            self.calls.append((parts.path, query))
            results = self.el_done if query.get("status") == "finished" else self.el_open
            return json.dumps({"count": len(results), "next": None, "results": results}).encode()
        if parts.path == "/api/v2/ratings/":
            self.calls.append((parts.path, query))
            return json.dumps({"next": None, "results": [
                {"team": {"id": 10}, "global_rating": 1800.0, "global_rating_status": "ok", "global_matches": 300},
                {"team": {"id": 77}, "global_rating": 1550.5, "global_rating_status": "ok", "global_matches": 40},
                {"team": {"id": 99}, "global_rating": None, "global_rating_status": "not_linked"}]}).encode()
        if parts.path == "/api/v2/events/790/stats/":
            self.calls.append((parts.path, query))
            side = lambda shots, corners, y, r: {"ball_possession": 55, "total_shots": shots, "shots_on_target": 5,
                                                 "corner_kicks": corners, "fouls": 11, "yellow_cards": y,
                                                 "red_cards": r, "offsides": 2}
            return json.dumps({"event_id": 790, "stats": {"home": side(14, 6, 2, None),
                                                          "away": side(9, None, 3, 1)}}).encode()
        if parts.path.endswith("/stats/"):  # A finished Serie A match (league stats, 2026-12-13).
            self.calls.append((parts.path, query))
            side = {"total_shots": 12, "shots_on_target": 4, "corner_kicks": 5, "fouls": 10,
                    "yellow_cards": 1, "red_cards": 0, "expected_goals": 1.4}
            return json.dumps({"stats": {"home": side, "away": {**side, "expected_goals": 0.7}}}).encode()
        if parts.path.startswith("/api/v2/events/800/"):
            self.calls.append((parts.path, query))
            if parts.path.endswith("odds/"):
                return json.dumps({"event_id": 800, "odds": {"home_win": 1.8, "draw": 3.6, "away_win": 4.5}}).encode()
            return json.dumps({"event_id": 800, "lineup_status": "predicted"}).encode()
        return super().fetch(url, token)

    def cups(self, config=None):
        return bsd.collect_cups(self.root, config or {"competitions": ["SA"], "cups": ["EL"], "daily_budget": 100},
                                lambda: self.now, "t" * 40, fetch=self.fetch, sleep=lambda s: None)

    def test_cup_calendar_and_results_with_domestic_club_ids(self):
        rows, status = self.cups()
        self.assertEqual(status["status"], "ok")
        (fixture,) = rows["fixture"]
        self.assertEqual((fixture["match_id"], fixture["competition"], fixture["season"], fixture["status"]),
                         ("bsd-800", "EL", "2026", "SCHEDULED"))
        self.assertEqual((fixture["home"], fixture["away"]), ("fd-1", "bsd-77"))  # Mapped from Serie A.
        (result,) = rows["result"]  # The finished match without a score is left out.
        self.assertEqual((result["match_id"], result["home"], result["score"]), ("bsd-790", "fd-2", [2, 1]))
        self.assertEqual(rows["coverage"][0]["status"], "COMPLETE")
        sources = {bsd.PROVIDER: ({"fixture", "result"}, bsd.PROVIDER, T - timedelta(days=1))}
        # Statistics are passed on only with a reviewed tactical use (ff_daily_autonomous).
        out, rejected = ff_daily.snapshot({**rows, "tactical": [], "generated_at": dt(self.now)}, sources, self.now)
        self.assertEqual((len(out["fixture"]), len(out["result"]), len(out["coverage"]), rejected), (1, 1, 1, {}))
        state = json.loads((self.root / bsd.STATE).read_text())
        self.assertEqual(state["cup_ids"]["77"], "bsd-77")
        self.assertEqual({k: v[0] for k, v in state["global"]["ratings"].items()}, {"10": 1800.0, "77": 1550.5})
        self.assertEqual(status["rated_clubs"], 2)
        import ff_daily_cup as cup
        ratings = cup.load_ratings(self.root)
        self.assertEqual((ratings["fd-1"][0], ratings["bsd-77"][0]), (1800.0, 1550.5))
        rows2, _ = self.cups()  # Same day: ratings are not read again.
        self.assertEqual(sum(p == "/api/v2/ratings/" for p, _ in self.calls), 1)
        self.assertEqual(state["names"]["bsd-77"], "T77")

    def test_national_cup_keeps_only_matches_of_followed_clubs(self):
        def fetch(url, token):
            query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
            if query.get("league_id") != "39":
                return self.fetch(url, token)
            done = lambda i, h, a: {**event(i, T - timedelta(days=1), h, a, league=39, status="finished"),
                                    "home_score": 1, "away_score": 0}
            rows = ([done(890, 501, 502), done(891, 503, 20)] if query.get("status") == "finished" else
                    [event(900, self.EL_KICK, 501, 502, league=39), event(901, self.EL_KICK, 10, 503, league=39)])
            return json.dumps({"next": None, "results": rows}).encode()
        config = {"competitions": ["SA"], "cups": ["FAC"], "daily_budget": 100}
        rows, status = bsd.collect_cups(self.root, config, lambda: self.now, "t" * 40, fetch=fetch,
                                        sleep=lambda s: None)
        self.assertEqual(status["status"], "ok")
        self.assertEqual([(f["match_id"], f["competition"], f["home"]) for f in rows["fixture"]],
                         [("bsd-901", "FAC", "fd-1")])
        self.assertEqual([r["match_id"] for r in rows["result"]], ["bsd-891"])
        self.assertEqual(rows["coverage"][0]["status"], "COMPLETE")
        state = json.loads((self.root / bsd.STATE).read_text())
        self.assertNotIn("bsd-890", [*state["stats_queue"], *state["stats_done"]])
        self.assertNotIn("501", state["cup_ids"])

    def test_every_national_cup_is_known_everywhere(self):
        import ff_daily_cup, ff_daily_page, ff_dashboard
        for code in bsd.NATIONAL_CUPS:
            self.assertIn(code, ff_daily.COMPETITIONS)
            self.assertIn(code, ff_daily_cup.CUPS)
            self.assertIn(code, ff_dashboard.CUPS)
            self.assertEqual(ff_daily_page.COMPETITION[code], ff_dashboard.COMP[code])

    def test_finished_cup_matches_get_their_statistics_once(self):
        rows, status = self.cups()
        (t,) = [r for r in rows["tactical"] if r["competition"] == "EL"]
        self.assertEqual((t["match_id"], t["home"], t["competition"]), ("bsd-790", "fd-2", "EL"))
        self.assertEqual(t["metrics"]["shots"], [14.0, 9.0])
        self.assertNotIn("corners", t["metrics"])  # One side unknown: not a count.
        self.assertEqual(t["metrics"]["cards"], [2, 4])
        sources = {bsd.PROVIDER: ({"fixture", "result", "tactical"}, bsd.PROVIDER, T - timedelta(days=1))}
        out, rejected = ff_daily.snapshot({**rows, "generated_at": dt(self.now)}, sources, self.now)
        self.assertEqual((len(out["tactical"]), rejected), (len(rows["tactical"]), {}))
        # Finished league matches get theirs too, under their Football-Data.org ids, with xG.
        league = [r for r in rows["tactical"] if r["competition"] == "SA"]
        self.assertTrue(league and all(r["match_id"].startswith("fd-") for r in league))
        self.assertEqual(league[0]["metrics"]["xg"], [1.4, 0.7])
        self.calls.clear()
        rows, _ = self.cups()
        self.assertEqual((rows["tactical"], [p for p, _ in self.calls if p.endswith("/stats/")]), ([], []))

    def test_league_stats_respect_their_daily_cap(self):
        with patch.object(bsd, "LEAGUE_STATS_PER_DAY", 0):
            rows, _ = self.cups()
        self.assertEqual([r for r in rows["tactical"] if r["competition"] == "SA"], [])
        self.assertTrue([r for r in rows["tactical"] if r["competition"] == "EL"])  # Cups unaffected.

    def test_bsd_calendar_leagues_wait_in_the_league_queue(self):
        state = {"stats_queue": {"bsd-1": {"competition": "SB", "kickoff": "2026-12-02T18:00:00+00:00"},
                                 "bsd-2": {"competition": "EL", "kickoff": "2026-11-01T18:00:00+00:00"}},
                 "used": 0}
        calls = []
        class C:
            def call(self, path):
                calls.append(path)
                return {}, "x", self.now
        c = C(); c.now = self.now
        with patch.object(bsd, "LEAGUE_STATS_PER_DAY", 0):
            bsd.cup_stats(c, state, 100, self.now, defaultdict(int))
        self.assertEqual(calls, ["/events/2/stats/"])  # The cup is read, Serie B waits for the league cap.

    def test_season_read_once_and_club_ids_frozen(self):
        self.cups()
        season_calls = [q for p, q in self.calls if q.get("league_id") == "8" and q.get("status") == "finished"]
        self.assertEqual(season_calls[0]["date_from"], "2026-07-01")
        state = json.loads((self.root / bsd.STATE).read_text())
        state["teams"]["SA"]["map"]["77"] = "fd-7"  # Learned later: the cup keeps the first id.
        (self.root / bsd.STATE).write_text(json.dumps(state))
        self.calls.clear()
        rows, _ = self.cups()
        self.assertEqual(rows["fixture"][0]["away"], "bsd-77")
        season_calls = [q for p, q in self.calls if q.get("league_id") == "8" and q.get("status") == "finished"]
        self.assertEqual(season_calls[0]["date_from"], "2026-11-30")
        self.assertFalse([q for p, q in self.calls if q.get("league_id") == "4"])  # Mapping still fresh.

    def test_cup_fixture_linked_by_event_id_for_lineups_and_odds(self):
        rows, _ = self.cups()
        found, status = bsd.collect(self.root, {"competitions": ["SA"], "cups": ["EL"], "daily_budget": 100},
                                    rows["fixture"], {"morning_day": "2026-12-03"}, lambda: self.now, "t" * 40,
                                    fetch=self.fetch, sleep=lambda s: None)
        self.assertEqual(status["linked_fixtures"], 1)
        self.assertTrue(any(m["match_id"] == "bsd-800" and m["market"] == "1X2_FT" for m in found["market"]))

    def test_phases_limit_the_cup_work(self):
        """Owner 2026-12-20: stats only at night, nothing for cups without a due pre-match forecast."""
        config = {"competitions": ["SA"], "cups": ["EL"], "daily_budget": 100}
        run = lambda plan: bsd.collect_cups(self.root, config, lambda: self.now, "t" * 40, fetch=self.fetch,
                                            sleep=lambda s: None, plan=plan)
        rows, status = run({"label": "morning", "morning_day": "2026-12-03", "prematch": []})
        self.assertEqual((status["work"], rows["tactical"]), ("morning", []))
        self.assertFalse([p for p, _ in self.calls if p.endswith("/stats/")])
        self.assertEqual(len(rows["fixture"]), 1)
        self.calls.clear()
        rows, status = run({"label": "prematch", "morning_day": None, "prematch": ["fd-100"]})
        self.assertEqual((status["calls"], self.calls), (0, []))
        self.assertEqual([c["competition"] for c in rows["coverage"]], ["EL"])  # Morning report kept.
        rows, status = run({"label": "prematch", "morning_day": None, "prematch": ["bsd-800"]})
        self.assertEqual([q.get("status") for _, q in self.calls], [None])  # Calendar only.
        self.assertEqual(rows["fixture"][0]["match_id"], "bsd-800")
        self.calls.clear()
        rows, status = run({"label": "night", "night_day": "2026-12-03", "prematch": []})
        self.assertTrue([r for r in rows["tactical"] if r["competition"] == "EL"])
        self.assertFalse([p for p, _ in self.calls if p == "/api/v2/ratings/"])

    def test_cups_off_and_unknown_cup_rejected(self):
        self.assertEqual(self.cups({"competitions": ["SA"]})[1]["status"], "off")
        with self.assertRaises(ValueError):
            bsd.validate({"competitions": ["SA"], "cups": ["XX"]})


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
        # The consensus price is a reference for outcomes no single book quotes.
        best = model.best_prices(self.rows(bsd.BOOK), fixture, T, stamp)
        self.assertEqual({v["bookmaker"] for v in best.values()}, {bsd.BOOK})
        self.assertIn(("home", "no"), best)
        # A single ordinary bookmaker is still not enough.
        self.assertIsNone(model.market(self.rows("bsd-other"), fixture, T, stamp))
        self.assertIsNone(model.market_total(self.rows("bsd-other"), fixture, T, stamp))


class BsdArchive(Folder):
    def test_a_long_statistics_queue_does_not_reset_the_state(self):
        # 22/12/2026: 390 KB with the national cups, against a limit of 400 KB.
        state = {"used": 130, "stats_queue": {f"bsd-{i}": {"home": "x" * 200} for i in range(3000)}}
        path = self.root / bsd.STATE
        path.write_text(json.dumps(state))
        path.chmod(0o600)
        self.assertGreater(path.stat().st_size, 600_000)
        self.assertEqual(bsd.load_state(self.root, bsd.STATE), state)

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

    def test_cups_need_reviewed_fixture_and_result_use(self):
        config = {**self.config, "bsd": {"competitions": ["SA"], "cups": ["EL"]}}
        self.policy(["news", "market"])
        with self.assertRaises(ValueError):
            auto.reviewed(config, self.root, T)
        policy = json.loads((self.root / "source-policy.json").read_text())
        policy["sources"] = [x for x in policy["sources"] if x["provider"] != bsd.PROVIDER]
        self.write("source-policy.json", policy)
        self.policy(["news", "market", "fixture", "result"])
        auto.reviewed(config, self.root, T)


if __name__ == "__main__":
    unittest.main()
