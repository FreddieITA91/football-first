from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

import ff_daily_fdcouk as fdcouk
import ff_daily_model as model
from ff_daily import stamp
from test_ff_daily import T, dt, evidence, fixture

LONDON = ZoneInfo("Europe/London")
HEAD = "Div,Date,Time,HomeTeam,AwayTeam,Referee,B365H,B365D,B365A,BWH,BWD,BWA,MaxH,MaxD,MaxA,AvgH,AvgD,AvgA\n"
CFG = {"competitions": ["BL1"], "team_aliases": {"BL1": {"Home FC": "h", "Away FC": "a", "Other": "o"}}}


def line(kickoff, home="Home FC", away="Away FC", div="D1", b365=("2.1", "3.6", "3.4"), bw=("2.0", "3.7", "3.5")):
    local = kickoff.astimezone(LONDON)
    return ",".join([div, local.strftime("%d/%m/%Y"), local.strftime("%H:%M"), home, away, "",
                     *b365, *bw, "2.2", "3.8", "3.6", "2.05", "3.65", "3.45"]) + "\n"


class FootballDataCoUk(unittest.TestCase):
    def setUp(self):
        self.kickoff = T + timedelta(hours=12)
        self.f = {**fixture("future", self.kickoff, "h", "a"), "status": "SCHEDULED"}

    def test_decode_maps_reviewed_aliases_and_individual_books_only(self):
        raw = (HEAD + line(self.kickoff) + line(self.kickoff, "Unknown", "Away FC")
               + line(self.kickoff, div="I1") + line(self.kickoff + timedelta(hours=2))).encode()
        rows, digest = fdcouk.decode(raw, ["BL1"], CFG["team_aliases"], [self.f], T)
        self.assertEqual(sorted(r["bookmaker"] for r in rows), ["b365", "bw"])  # Max/Avg are aggregates.
        self.assertEqual(rows[0]["decimal"], [2.1, 3.6, 3.4])
        self.assertEqual({r["match_id"] for r in rows}, {"future"})
        self.assertEqual(rows[0]["payload_hash"], digest)
        self.assertEqual(rows[0]["source_ref"], fdcouk.URL)

    def test_decode_drops_duplicates_started_matches_and_bad_prices(self):
        dup = (HEAD + line(self.kickoff) + line(self.kickoff + timedelta(minutes=15))).encode()
        self.assertEqual(fdcouk.decode(dup, ["BL1"], CFG["team_aliases"], [self.f], T)[0], [])
        late = (HEAD + line(self.kickoff)).encode()
        self.assertEqual(fdcouk.decode(late, ["BL1"], CFG["team_aliases"], [self.f], self.kickoff)[0], [])
        bad = (HEAD + line(self.kickoff, b365=("1.0", "3", "4"), bw=("x", "", "3"))).encode()
        self.assertEqual(fdcouk.decode(bad, ["BL1"], CFG["team_aliases"], [self.f], T)[0], [])

    def test_validate_rejects_unreviewed_configuration(self):
        for cfg in ({"competitions": ["XX"], "team_aliases": {}},
                    {"competitions": ["BL1"], "team_aliases": {}},
                    {"competitions": ["BL1"], "team_aliases": {"BL1": {"A": "h", "B": "h"}}},
                    {"competitions": ["BL1"], "team_aliases": {"BL1": {"A": "bad id", "B": "a"}}}):
            with self.assertRaises(ValueError):
                fdcouk.validate(cfg)

    def test_collect_fetches_once_per_window_archives_and_backs_off(self):
        raw = (HEAD + line(self.kickoff)).encode()
        calls = []
        now = [T]

        def fetch(url):
            calls.append(url)
            return raw
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            rows, status = fdcouk.collect(root, CFG, [self.f], lambda: now[0], fetch)
            self.assertEqual((len(rows), status["matched_fixtures"]), (2, 1))
            self.assertEqual(len(list((root / fdcouk.RAW).glob("*.csv"))), 1)
            self.assertEqual(fdcouk.collect(root, CFG, [self.f], lambda: now[0], fetch)[1]["fetched"], False)
            now[0] += timedelta(hours=3)
            self.assertEqual(len(fdcouk.collect(root, CFG, [self.f], lambda: now[0], fetch)[0]), 2)
            self.assertEqual(len(calls), 2)
            tomorrow = {**self.f, "kickoff": dt(self.kickoff + timedelta(days=1))}
            self.assertEqual(fdcouk.collect(root, CFG, [tomorrow], lambda: now[0], fetch)[1]["fetched"], False)

            def refuse(url):
                raise HTTPError(url, 429, "slow down", {"Retry-After": "86400"}, io.BytesIO())
            now[0] += timedelta(hours=3)
            self.assertEqual(fdcouk.collect(root, CFG, [self.f], lambda: now[0], refuse)[1]["status"], "http_error")
            now[0] += timedelta(hours=3)
            self.assertEqual(fdcouk.collect(root, CFG, [self.f], lambda: now[0], fetch)[1]["status"], "backoff")


class MarketProfile(unittest.TestCase):
    def quote(self, book, at, prices, provider="csv"):
        return {**evidence(provider, f"{book}-{dt(at)}", at), "match_id": "m", "bookmaker": book,
                "market": "1X2_FT", "decimal": prices}

    def test_single_snapshot_books_give_consensus_without_movement(self):
        f = fixture("m", T + timedelta(hours=5), "h", "a")
        rows = [self.quote("one", T - timedelta(minutes=5), [2.0, 3.5, 4.0]),
                self.quote("two", T - timedelta(minutes=5), [2.1, 3.4, 3.9])]
        provider, fair, movement, books = model.market(rows, f, T, stamp)
        self.assertEqual((provider, books, movement), ("csv", 2, [0.0, 0.0, 0.0]))
        self.assertAlmostEqual(sum(fair), 1)
        self.assertGreater(fair[0], fair[2])
        self.assertIsNone(model.market(rows[:1], f, T, stamp))  # One book is not a consensus.
        stale = [self.quote(b, T - timedelta(hours=7), [2.0, 3.5, 4.0]) for b in ("one", "two")]
        self.assertIsNone(model.market(stale, f, T, stamp))


if __name__ == "__main__":
    unittest.main()


OU_HEAD = "Div,Date,Time,HomeTeam,AwayTeam,B365H,B365D,B365A,BWH,BWD,BWA,B365>2.5,B365<2.5,BFE>2.5,BFE<2.5\n"


def ou_line(kickoff, b365=("1.8", "2.0"), bfe=("1.85", "2.1")):
    local = kickoff.astimezone(LONDON)
    return ",".join(["D1", local.strftime("%d/%m/%Y"), local.strftime("%H:%M"), "Home FC", "Away FC",
                     "2.1", "3.6", "3.4", "2.0", "3.7", "3.5", *b365, *bfe]) + "\n"


SEASON_HEAD = "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,HxG,AxG,HS,AS,HST,AST,HF,AF,HC,AC,HY,AY,HR,AR\n"


def season_line(kickoff, home="Home FC", away="Away FC", score=("2", "1"), xg=("1.4", "0.9")):
    local = kickoff.astimezone(LONDON)
    return ",".join(["D1", local.strftime("%d/%m/%Y"), local.strftime("%H:%M"), home, away, *score, *xg,
                     "14", "9", "5", "3", "11", "13", "6", "4", "2", "3", "0", "1"]) + "\n"


class Totals(unittest.TestCase):
    def test_decode_emits_over_under_for_individual_books(self):
        k = T + timedelta(hours=12)
        f = {**fixture("future", k, "h", "a"), "status": "SCHEDULED"}
        rows, _ = fdcouk.decode((OU_HEAD + ou_line(k)).encode(), ["BL1"], CFG["team_aliases"], [f], T)
        ou = sorted((r["bookmaker"], r["decimal"]) for r in rows if r["market"] == "OU25_FT")
        self.assertEqual(ou, [("b365", [1.8, 2.0]), ("bfe", [1.85, 2.1])])
        self.assertEqual(len([r for r in rows if r["market"] == "1X2_FT"]), 2)

    def test_market_total_needs_two_books_and_sane_margin(self):
        f = fixture("m", T + timedelta(hours=5), "h", "a")
        q = lambda book, prices, market="OU25_FT", at=T - timedelta(minutes=5): {
            **evidence("csv", f"{book}-{market}", at), "match_id": "m", "bookmaker": book,
            "market": market, "decimal": prices}
        rows = [q("one", [1.8, 2.0]), q("two", [1.9, 1.95])]
        over = model.market_total(rows, f, T, stamp)
        self.assertTrue(.45 < over < .55)
        self.assertIsNone(model.market_total(rows[:1], f, T, stamp))
        self.assertIsNone(model.market_total([q("one", [1.2, 1.2]), q("two", [1.2, 1.2])], f, T, stamp))
        self.assertIsNone(model.market_total([q("one", [1.8, 2.0], at=T - timedelta(hours=7)),
                                              q("two", [1.8, 2.0], at=T - timedelta(hours=7))], f, T, stamp))
        # 1X2 rows never leak into the totals consensus and vice versa.
        self.assertIsNone(model.market_total([q("one", [2, 3.4, 3.6], "1X2_FT"),
                                              q("two", [2, 3.4, 3.6], "1X2_FT")], f, T, stamp))
        self.assertIsNone(model.market(rows, f, T, stamp))


class SeasonResults(unittest.TestCase):
    def setUp(self):
        self.k = T - timedelta(days=2)
        self.known = [{"match_id": "fd-9", "competition": "BL1", "season": "2026", "home": "h", "away": "a",
                       "kickoff": dt(self.k)}]

    def test_decode_results_matches_known_and_keeps_tactical(self):
        raw = (SEASON_HEAD + season_line(self.k) + season_line(self.k, "Other", "Away FC")
               + season_line(self.k + timedelta(days=1), score=("", ""))).encode()
        results, tactical, _ = fdcouk.decode_results(raw, "BL1", CFG["team_aliases"], self.known, T, "https://x.example/D1.csv")
        self.assertEqual([(r["match_id"], r["score"], r["kickoff"]) for r in results], [("fd-9", [2, 1], dt(self.k))])
        self.assertEqual(tactical[0]["metrics"], {"xg": [1.4, .9], "shots": [14, 9], "shots_on_target": [5, 3],
                                                  "corners": [6, 4], "fouls": [11, 13], "cards": [2, 4]})
        old_format = (SEASON_HEAD.replace(",HY,AY,HR,AR", "") + season_line(self.k).rsplit(",", 4)[0] + "\n").encode()
        tactical = fdcouk.decode_results(old_format, "BL1", CFG["team_aliases"], self.known, T, "https://x")[1]
        self.assertNotIn("cards", tactical[0]["metrics"])
        self.assertEqual(tactical[0]["metrics"]["corners"], [6, 4])
        dup = (SEASON_HEAD + season_line(self.k) + season_line(self.k + timedelta(minutes=10), score=("0", "2"))).encode()
        self.assertEqual(fdcouk.decode_results(dup, "BL1", CFG["team_aliases"], self.known, T, "https://x")[:2], ([], []))

    def test_season_days_span_the_running_season(self):
        self.assertEqual(fdcouk.season_days(datetime(2026, 7, 1, 12, tzinfo=timezone.utc)), 1)
        self.assertEqual(fdcouk.season_days(datetime(2026, 12, 8, tzinfo=timezone.utc)), 161)
        self.assertEqual(fdcouk.season_days(datetime(2027, 5, 30, tzinfo=timezone.utc)), 334)

    def test_collect_results_daily_archive_and_backoff(self):
        raw = (SEASON_HEAD + season_line(self.k)).encode()
        calls, now = [], [T]
        def fetch(url):
            calls.append(url)
            return raw
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            r, t, status = fdcouk.collect_results(root, CFG, self.known, lambda: now[0], fetch)
            self.assertEqual((len(r), len(t), status["status"]), (1, 1, "ok"))
            self.assertTrue(calls[0].endswith("/mmz4281/2627/D1.csv"))
            self.assertEqual(fdcouk.collect_results(root, CFG, self.known, lambda: now[0], fetch)[2]["fetched"], [])
            now[0] += timedelta(hours=25)
            def refuse(url):
                raise HTTPError(url, 503, "down", {}, io.BytesIO())
            self.assertEqual(fdcouk.collect_results(root, CFG, self.known, lambda: now[0], refuse)[2]["status"], "partial")
            self.assertEqual(fdcouk.collect_results(root, CFG, self.known, lambda: now[0], fetch)[2]["status"], "backoff")
            (root / fdcouk.RESULT_STATE).write_text("{broken")
            (root / fdcouk.RESULT_STATE).chmod(0o600)
            now[0] += timedelta(hours=2)
            self.assertEqual(fdcouk.collect_results(root, CFG, self.known, lambda: now[0], fetch)[2]["status"], "ok")
            self.assertEqual(len(calls), 2)
