from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import ff_daily
import ff_daily_autonomous as auto
import ff_daily_cup as cup
import ff_daily_tsdb as tsdb
import test_ff_daily_autonomous
from test_ff_daily import T, dt
from test_ff_daily_cup import T as CUP_T, league, stamp

KICK = datetime(2026, 12, 22, 20, tzinfo=timezone.utc)


def event(**change):
    """The provider's answer for Inter-Lazio of 22/12/2026, reduced to the fields used."""
    return {"idEvent": "2612849", "idLeague": "4507", "strSeason": "2026", "strHomeTeam": "Inter Milan",
            "strAwayTeam": "Lazio", "idHomeTeam": "133681", "idAwayTeam": "133668", "intHomeScore": None,
            "intAwayScore": None, "strTimestamp": "2026-12-22T20:00:00", "strVenue": "Stadio Giuseppe Meazza",
            "strCountry": "Italy", "strPostponed": "no", "strStatus": "NS", **change}


class Collect(unittest.TestCase):
    def setUp(self):
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)
        self.root.chmod(0o700)
        self.now, self.calls, self.days = KICK - timedelta(hours=13), [], {"2026-12-22": [event()]}

    def fetch(self, url):
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self.assertEqual(query["l"], "4507")
        self.calls.append(query["d"])
        return json.dumps({"events": self.days.get(query["d"])}).encode()

    def collect(self, label="morning", prematch=(), fetch=None):
        return tsdb.collect(self.root, {"cups": ["SCI"]}, lambda: self.now, fetch=fetch or self.fetch,
                            plan={"label": label, "prematch": list(prematch)}, sleep=lambda s: None)

    def checked(self, rows):
        sources = {tsdb.PROVIDER: ({"fixture", "result"}, tsdb.PROVIDER, self.now - timedelta(days=1))}
        return ff_daily.snapshot({**rows, "generated_at": dt(self.now)}, sources, self.now)

    def test_fixture_then_result(self):
        rows, status = self.collect()
        self.assertEqual((status["status"], self.calls), ("ok", ["2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23"]))
        (f,) = rows["fixture"]
        self.assertEqual((f["match_id"], f["home"], f["away"], f["season"], f["status"], f["neutral"]),
                         ("tsdb-2612849", "fd-108", "fd-110", "2026", "SCHEDULED", False))
        out, rejected = self.checked(rows)
        self.assertEqual((len(out["fixture"]), len(out["coverage"]), rejected), (1, 1, {}))
        self.assertEqual(rows["coverage"][0]["status"], "COMPLETE")
        self.assertEqual(len(list((self.root / tsdb.RAW).glob("*.gz"))), 1)
        self.now = KICK + timedelta(hours=3)
        self.days["2026-12-22"] = [event(strStatus="FT", intHomeScore="1", intAwayScore="2")]
        rows, _ = self.collect("night")
        self.assertEqual((rows["fixture"], rows["result"][0]["score"]), ([], [1, 2]))
        self.assertEqual(self.checked(rows)[1], {})
        self.assertEqual(json.loads((self.root / tsdb.STATE).read_text())["cup_calendar"], [])

    def test_shootout_keeps_the_score_and_extra_time_gives_no_result(self):
        self.now = KICK + timedelta(hours=4)
        for status, results in (("PEN", 1), ("AET", 0), ("2H", 0)):
            self.days["2026-12-22"] = [event(strStatus=status, intHomeScore="1", intAwayScore="1")]
            rows, _ = self.collect("night")
            self.assertEqual((len(rows["result"]), rows["fixture"]), (results, []), status)

    def test_prematch_calls_only_for_its_own_match(self):
        self.collect()
        self.calls.clear()
        rows, status = self.collect("prematch", ["fd-1"])
        self.assertEqual((self.calls, status["calls"], len(rows["coverage"])), ([], 0, 1))
        rows, _ = self.collect("prematch", ["tsdb-2612849"])
        self.assertEqual((len(self.calls), len(rows["fixture"])), (4, 1))

    def test_malformed_event_is_partial_and_unknown_club_keeps_its_name(self):
        self.days["2026-12-22"] = [event(idAwayTeam="999", strAwayTeam="Altra"), event(idEvent="x"),
                                   event(idEvent="7", idLeague="4332"), event(idEvent="8", strTimestamp=None)]
        rows, _ = self.collect()
        self.assertEqual([f["away"] for f in rows["fixture"]], ["tsdb-999"])
        self.assertEqual(rows["coverage"][0]["status"], "PARTIAL")
        self.assertEqual(json.loads((self.root / tsdb.STATE).read_text())["names"], {"tsdb-999": "Altra"})

    def test_provider_trouble_is_reported_and_backs_off(self):
        def broken(url):
            raise HTTPError(url, 429, "slow down", {}, None)
        rows, status = self.collect(fetch=broken)
        self.assertEqual((rows["fixture"], status["status"], status["errors"]), ([], "api_error", ["http_429"]))
        self.assertEqual((self.collect()[1]["status"], self.calls), ("backoff", []))
        self.now += timedelta(hours=1)
        self.assertEqual(self.collect()[1]["status"], "ok")
        self.assertEqual(self.collect(fetch=lambda url: b"<html>")[1]["errors"], ["invalid_or_unavailable"])

    def test_neutral_ground(self):
        self.assertTrue(tsdb.neutral("fd-108", "King Saud University Stadium", "Saudi Arabia"))
        self.assertTrue(tsdb.neutral("fd-110", "Stadio Giuseppe Meazza", "Italy"))
        self.assertFalse(tsdb.neutral("fd-110", "Stadio Olimpico", "Italy"))

    def test_checkpoint_keeps_state_and_bundle(self):
        import ff_github_shadow
        self.collect()
        self.assertEqual(len(list(ff_github_shadow.archive_files(self.root))), 2)
        self.assertEqual(len(list(ff_github_shadow.runtime_files(self.root))), 2)


class NeutralProfile(unittest.TestCase):
    def test_no_home_advantage_and_same_total(self):
        hist = league("SA", "fd-a", "fd-b")
        f = {"competition": "SCI", "home": "fd-a", "away": "fd-a2", "match_id": "m", "season": "2026"}
        hist += [{**r, **{s: "fd-a2" if r[s] == "fd-a" else r[s] for s in ("home", "away")}, "match_id": r["match_id"] + "b"}
                 for r in hist if "fd-a" in (r["home"], r["away"])]
        home = cup.profile(hist, f, CUP_T, stamp)
        flat = cup.profile(hist, {**f, "neutral": True}, CUP_T, stamp)
        self.assertGreater(home["home"], home["away"])
        self.assertAlmostEqual(flat["home"], flat["away"], places=6)  # Equal clubs, neutral ground.
        self.assertAlmostEqual(flat["lambda_home"] * flat["lambda_away"], home["lambda_home"] * home["lambda_away"])


class Cycle(unittest.TestCase):
    setUp = test_ff_daily_autonomous.Autonomous.setUp
    write = test_ff_daily_autonomous.Autonomous.write
    set_responses = test_ff_daily_autonomous.Autonomous.set_responses
    fetch = test_ff_daily_autonomous.Autonomous.fetch

    def enable(self, uses=("fixture", "result")):
        policy = json.loads((self.root / "source-policy.json").read_text())
        policy["sources"].append({"provider": tsdb.PROVIDER, "origin_group": tsdb.PROVIDER, "uses": list(uses),
                                  "archive_raw": True, "approved_at": dt(T - timedelta(days=1)), "review_ref": "synthetic"})
        self.write("source-policy.json", policy)
        self.config = {**self.config, "target_competitions": ["BL1", "SCI"], "thesportsdb": {"cups": ["SCI"]}}
        self.write("autonomous.json", self.config)

    def job(self, fetch):
        return auto.run(self.root, clock=lambda: self.at, request=self.fetch, tsdb_fetch=fetch, sleep=lambda s: None)

    def test_review_is_required(self):
        self.enable(["fixture"])
        with self.assertRaises(ValueError):
            auto.reviewed(self.config, self.root, T)
        with self.assertRaises(ValueError):
            tsdb.validate({"cups": ["CI"]})

    def test_cycle_reads_the_cup_and_survives_an_outage(self):
        self.enable()
        health = self.job(lambda url: b'{"events": null}')
        self.assertEqual((health["feeds"][tsdb.PROVIDER]["status"], health["predictions_added"]), ("ok", 1))
        self.assertEqual(health["missing_or_partial_competitions"], [])

        def down(url):
            raise OSError("down")
        health = self.job(down)
        self.assertEqual(health["feeds"][tsdb.PROVIDER]["status"], "api_error")
        self.assertEqual(health["missing_or_partial_competitions"], ["SCI"])


if __name__ == "__main__":
    unittest.main()
