from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import ff_daily_apifootball as apif
import ff_daily_autonomous as auto
import ff_daily_schedule as schedule
from ff_daily import SCHEMA, run
import test_ff_daily
import test_ff_daily_autonomous
from test_ff_daily import T, dt, evidence

UTC = timezone.utc


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


class Folder(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"GITHUB_ACTIONS": "false"})
        env.start()
        self.addCleanup(env.stop)
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)

    def db(self):
        db = sqlite3.connect(self.root / "shadow.sqlite3")
        db.executescript(SCHEMA)
        return db


class Phase(Folder):
    def test_morning_once_then_idle_and_night_with_catch_up(self):
        # 3 December is winter time: Rome is UTC+1.
        self.assertEqual(schedule.phase(self.root, at("2026-12-03T06:30")), (None, None))
        label, plan = schedule.phase(self.root, at("2026-12-03T07:05"))
        self.assertEqual((label, plan["issue"], plan["revise"]), ("morning", True, False))
        schedule.done(self.root, plan)
        self.assertEqual(schedule.phase(self.root, at("2026-12-03T07:15")), (None, None))
        label, plan = schedule.phase(self.root, at("2026-12-03T22:56"))
        self.assertEqual((label, plan["issue"], plan["night_day"]), ("night", False, "2026-12-03"))
        schedule.done(self.root, plan)
        self.assertEqual(schedule.phase(self.root, at("2026-12-03T23:05")), (None, None))
        # The 23:55 start of the 4th never ran: the next start after midnight does it.
        label, plan = schedule.phase(self.root, at("2026-12-05T00:10"))
        self.assertEqual((label, plan["night_day"]), ("night", "2026-12-04"))

    def test_first_night_is_caught_up_after_midnight(self):
        # Only a morning was ever recorded (the first night start was missed): the night still runs.
        label, plan = schedule.phase(self.root, at("2026-12-09T07:10"))
        schedule.done(self.root, plan)
        label, plan = schedule.phase(self.root, at("2026-12-09T23:17"))
        self.assertEqual((label, plan["night_day"]), ("night", "2026-12-09"))
        schedule.done(self.root, plan)
        self.assertEqual(schedule.phase(self.root, at("2026-12-09T23:27")), (None, None))

    def test_summer_time_morning_is_still_eight_in_rome(self):
        self.assertEqual(schedule.phase(self.root, at("2026-07-10T05:55")), (None, None))
        self.assertEqual(schedule.phase(self.root, at("2026-07-10T06:01"))[0], "morning")

    def test_prematch_due_only_inside_the_lead_and_once(self):
        schedule.done(self.root, {"morning_day": "2026-12-03"})
        db = self.db()
        kickoff = at("2026-12-03T19:00")
        db.execute("INSERT INTO forecasts VALUES (?,?,?,?)", ("m1", dt(kickoff), dt(at("2026-12-03T07:05")),
                                                              json.dumps({"issued": "x"})))
        # Issued inside the lead: nothing to revise.
        db.execute("INSERT INTO forecasts VALUES (?,?,?,?)", ("m2", dt(kickoff), dt(at("2026-12-03T18:30")),
                                                              json.dumps({"issued": "x"})))
        db.commit()
        self.assertEqual(schedule.phase(self.root, at("2026-12-03T18:00")), (None, None))
        label, plan = schedule.phase(self.root, at("2026-12-03T18:15"))
        self.assertEqual((label, plan["prematch"], plan["revise"]), ("prematch", ["m1"], True))
        db.execute("UPDATE forecasts SET body=? WHERE id='m1'", (json.dumps({"early": {}}),))
        db.commit()
        db.close()
        self.assertEqual(schedule.phase(self.root, at("2026-12-03T18:25")), (None, None))


class ScheduledCycle(unittest.TestCase):
    """ff_daily.run with a plan: issue today in the morning, revise once before kickoff."""
    setUp = test_ff_daily.Daily.setUp
    write = test_ff_daily.Daily.write
    inputs = test_ff_daily.Daily.inputs

    def lineups(self, f, when):
        return [{**evidence("club", f"lineup-{team}", when), "match_id": f["match_id"], "team": team,
                 "kind": "lineup", "summary": f"Modulo 4-3-3. Titolari: {team}1, {team}2"} for team in ("h", "a")]

    def morning(self):
        f, rows = self.inputs()
        tomorrow = {**rows["fixture"][0], "match_id": "tomorrow", "kickoff": dt(T + timedelta(hours=26)),
                    **evidence("fixtures", "tomorrow", T)}
        rows["fixture"].append({**tomorrow, "match_id": "tomorrow"})
        self.write("snapshot.json", rows)
        report = run(self.root, T, plan={"issue": True, "revise": False})
        self.assertEqual((report["predictions_added"], report["calendar_count"]), (1, 1))
        return f, rows

    def prematch(self, f, rows, when, news, prices=(1.6, 4.0, 5.5), await_lineups=True):
        quotes = [{**evidence("book", f"late-{b}-{when}", when - timedelta(minutes=5)), **f, "bookmaker": b,
                   "market": "1X2_FT", "decimal": list(prices)} for b in ("a", "b")]
        self.write("snapshot.json", {**rows, "generated_at": dt(when), "market": quotes, "news": news,
                                     "fixture": [{**rows["fixture"][0], **evidence("fixtures", "future", when)}]})
        return run(self.root, when, plan={"issue": True, "revise": True, "await_lineups": await_lineups})

    def stored(self):
        db = sqlite3.connect(self.root / "shadow.sqlite3")
        body = db.execute("SELECT body FROM forecasts WHERE id='future'").fetchone()[0]
        db.close()
        return json.loads(body)

    def test_morning_issues_today_only_and_waits_for_the_revision_window(self):
        f, rows = self.morning()
        self.write("snapshot.json", {**rows, "generated_at": dt(T + timedelta(minutes=30))})
        report = run(self.root, T + timedelta(minutes=30), plan={"issue": True, "revise": True})
        self.assertEqual(report["skips"], {"already_issued": 1})

    def test_revision_waits_for_lineups_then_reports_odds_drop_and_absences(self):
        f, rows = self.morning()
        kickoff = T + timedelta(hours=2)
        first = self.prematch(f, rows, kickoff - timedelta(minutes=50), [])
        self.assertEqual(first["skips"], {"awaiting_lineups": 1})
        second = self.prematch(f, rows, kickoff - timedelta(minutes=40),
                               self.lineups(f, kickoff - timedelta(minutes=41)))
        self.assertEqual(second["skips"], {"revised": 1})
        p = self.stored()
        check = p["prematch"]
        self.assertEqual(check["lineups"], ["a", "h"])
        self.assertIn("home", check["odds_drops"])  # 1.6 is far shorter than the morning price.
        self.assertGreater(check["odds_shift"][0], 0.03)
        self.assertEqual(check["absences"], 1)  # The morning absence is kept for the revision.
        self.assertIn("market", p["early"])
        page = (self.root / "PRONOSTICI.md").read_text(encoding="utf-8")
        self.assertIn("**Controllo pre-partita**", page)
        self.assertIn("quota in calo su 1", page)
        self.assertIn("Formazione h: Modulo 4-3-3", page)
        late = self.prematch(f, rows, kickoff - timedelta(minutes=30), [])
        self.assertEqual(late["skips"], {"already_issued": 1})

    def test_without_lineups_the_revision_happens_at_the_fallback(self):
        f, rows = self.morning()
        kickoff = T + timedelta(hours=2)
        self.assertEqual(self.prematch(f, rows, kickoff - timedelta(minutes=30), [])["skips"],
                         {"awaiting_lineups": 1})
        self.assertEqual(self.prematch(f, rows, kickoff - timedelta(minutes=20), [])["skips"], {"revised": 1})
        self.assertEqual(self.stored()["prematch"]["lineups"], [])

    def test_without_a_lineup_feed_the_first_prematch_run_revises(self):
        f, rows = self.morning()
        kickoff = T + timedelta(hours=2)
        report = self.prematch(f, rows, kickoff - timedelta(minutes=50), [], await_lineups=False)
        self.assertEqual(report["skips"], {"revised": 1})

    def test_night_plan_issues_nothing(self):
        f, rows = self.inputs()
        self.write("snapshot.json", rows)
        report = run(self.root, T, plan={"issue": False, "revise": False})
        self.assertEqual((report["predictions_added"], report["skips"]), (0, {"deferred_schedule": 1}))


def api_item(fid, kickoff, home, away, league=135, status="NS"):
    return {"fixture": {"id": fid, "date": dt(kickoff), "status": {"short": status}},
            "league": {"id": league, "season": 2026},
            "teams": {"home": {"id": home, "name": f"T{home}"}, "away": {"id": away, "name": f"T{away}"}}}


class ApiFootball(Folder):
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
        self.answers = {}

    def fetch(self, url, token):
        parts = urlsplit(url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.calls.append((parts.path, query))
        if parts.path == "/fixtures" and "date" in query:
            body = {"response": [api_item(500, self.KICK, 10, 20)]}
        elif parts.path == "/fixtures":
            body = {"response": [api_item(api, kick, h, a, status="FT") for _, kick, _, _, api, h, a in self.past]
                    + [api_item(500, self.KICK, 10, 20)]}
        elif parts.path == "/injuries":
            body = {"response": [{"player": {"id": 7, "name": "Rossi", "type": "Missing Fixture",
                                             "reason": "Red Card"}, "team": {"id": 10}, "fixture": {"id": 500}},
                                 {"player": {"id": 8, "name": "Bianchi", "type": "Questionable",
                                             "reason": "Knee Injury"}, "team": {"id": 20}, "fixture": {"id": 500}}]}
        elif parts.path == "/odds":
            body = {"paging": {"current": 1, "total": 1}, "response": [{"fixture": {"id": 500}, "bookmakers": [
                {"name": "Bet365", "bets": [
                    {"name": "Match Winner", "values": [{"value": "Home", "odd": "2.10"}, {"value": "Draw", "odd": "3.30"},
                                                         {"value": "Away", "odd": "3.60"}]},
                    {"name": "Goals Over/Under", "values": [{"value": "Over 2.5", "odd": "1.90"},
                                                             {"value": "Under 2.5", "odd": "1.95"}]}]}]}]}
        elif parts.path == "/fixtures/lineups":
            body = {"response": self.answers.get("lineups", [])}
        else:
            raise AssertionError(parts.path)
        body = self.answers.get("override", body)
        return json.dumps({"errors": [], **body}).encode()

    def collect(self, plan, token="a" * 32, budget=90):
        return apif.collect(self.root, {"competitions": ["SA", "PL"], "daily_budget": budget}, self.calendar,
                            plan, lambda: self.now, token, fetch=self.fetch, sleep=lambda s: None)

    def test_clubs_are_mapped_by_kickoff_and_morning_reads_absences_and_odds(self):
        rows, status = self.collect({"morning_day": "2026-12-03", "prematch": [], "label": "morning"})
        self.assertEqual(status["status"], "ok")
        state = json.loads((self.root / apif.STATE).read_text())
        self.assertEqual(state["teams"]["SA"]["map"], {"10": "fd-1", "20": "fd-2", "30": "fd-3"})
        self.assertEqual(state["fixtures"], {"fd-100": 500})
        kinds = sorted((n["team"], n["kind"], n.get("player")) for n in rows["news"])
        self.assertEqual(kinds, [("fd-1", "suspension", "apif-7"), ("fd-2", "injury", "apif-8")])
        self.assertIn("(in dubbio)", [n for n in rows["news"] if n["team"] == "fd-2"][0]["summary"])
        self.assertEqual(sorted(r["market"] for r in rows["market"]), ["1X2_FT", "OU25_FT"])
        self.assertEqual(rows["market"][0]["bookmaker"], "apif-bet365")
        self.assertEqual([c[0] for c in self.calls], ["/fixtures", "/fixtures", "/injuries", "/odds"])
        self.assertEqual(self.calls[0][1]["league"], "135")  # Only leagues playing today.
        bundle = next((self.root / apif.RAW).glob("*.gz"))
        self.assertEqual(hashlib.sha256(bundle.read_bytes()).hexdigest(), bundle.stem)
        self.assertEqual(len(json.loads(gzip.decompress(bundle.read_bytes()))), 4)
        self.assertEqual(status["used_today"], 4)

    def test_prematch_reads_lineups_then_odds_and_retries_until_they_exist(self):
        self.collect({"morning_day": "2026-12-03", "prematch": [], "label": "morning"})
        self.calls.clear()
        self.now = self.KICK - timedelta(minutes=50)
        plan = {"morning_day": None, "prematch": ["fd-100"], "label": "prematch"}
        rows, status = self.collect(plan)
        self.assertEqual(([c[0] for c in self.calls], rows["news"]), (["/fixtures/lineups"], []))
        self.answers["lineups"] = [{"team": {"id": team}, "formation": "4-3-3",
                                    "startXI": [{"player": {"name": f"P{team}-{i}"}} for i in range(11)]}
                                   for team in (10, 20)]
        self.calls.clear()
        self.now = self.KICK - timedelta(minutes=40)
        rows, status = self.collect(plan)
        self.assertEqual([c[0] for c in self.calls], ["/fixtures/lineups", "/odds"])
        self.assertEqual(sorted(n["team"] for n in rows["news"]), ["fd-1", "fd-2"])
        self.assertTrue(rows["news"][0]["summary"].startswith("Modulo 4-3-3. Titolari: P10-0"))
        self.assertEqual(len(rows["market"]), 2)

    def test_budget_plan_errors_and_missing_key_never_raise(self):
        rows, status = self.collect({"morning_day": "2026-12-03", "prematch": []}, token=None)
        self.assertEqual(status, {"status": "credential_missing"})
        self.answers["override"] = {"errors": {"plan": "Free plans do not have access to this season"},
                                    "response": []}
        rows, status = self.collect({"morning_day": "2026-12-03", "prematch": []})
        self.assertEqual((status["status"], status["errors"]), ("api_error", ["plan"]))
        del self.answers["override"]
        rows, status = self.collect({"morning_day": "2026-12-03", "prematch": []}, budget=10)
        state = json.loads((self.root / apif.STATE).read_text())
        state["used"] = 10
        (self.root / apif.STATE).write_text(json.dumps(state))
        self.calls.clear()
        self.now = self.KICK - timedelta(minutes=40)
        rows, status = self.collect({"morning_day": None, "prematch": ["fd-100"]}, budget=10)
        self.assertEqual((self.calls, status["errors"]), ([], ["budget"]))

    def test_ambiguous_slots_need_known_clubs(self):
        known = [{"competition": "SA", "kickoff": dt(T), "home": "fd-1", "away": "fd-2"},
                 {"competition": "SA", "kickoff": dt(T), "home": "fd-3", "away": "fd-4"}]
        fixtures = [{"kickoff": T, "home": "10", "away": "20"}, {"kickoff": T, "home": "30", "away": "40"}]
        self.assertEqual(apif.derive("SA", fixtures, known), {})


class Archive(Folder):
    def test_hosted_checkpoint_keeps_timetable_state_and_compressed_bundles(self):
        import ff_github_shadow
        data = gzip.compress(b"[]", mtime=0)
        (self.root / "raw-apif").mkdir()
        (self.root / "raw-apif" / (hashlib.sha256(data).hexdigest() + ".gz")).write_bytes(data)
        for name in ("schedule.json", "apif-state.json"):
            (self.root / name).write_text("{}")
        found = {str(p).replace("\\", "/") for p in ff_github_shadow.archive_files(self.root)}
        self.assertEqual(len(found), 3)
        (self.root / "raw-apif" / "notes.txt").write_text("x")
        with self.assertRaises(ValueError):
            list(ff_github_shadow.archive_files(self.root))


class ScheduledAutonomous(unittest.TestCase):
    setUp = test_ff_daily_autonomous.Autonomous.setUp
    write = test_ff_daily_autonomous.Autonomous.write
    set_responses = test_ff_daily_autonomous.Autonomous.set_responses
    fetch = test_ff_daily_autonomous.Autonomous.fetch

    def job(self):
        return auto.run(self.root, clock=lambda: self.at, request=self.fetch, schedule_mode="scheduled")

    def test_morning_then_idle_without_requests_then_prematch_revision(self):
        health = self.job()  # 11:00 Rome: the morning work is due.
        self.assertEqual((health["phase"], health["predictions_added"]), ("morning", 1))
        before = (self.root / "daily.json").read_bytes()
        self.calls.clear()
        self.at = T + timedelta(minutes=10)
        self.assertEqual(self.job()["state"], "idle")
        self.assertEqual(self.calls, [])
        self.assertEqual((self.root / "daily.json").read_bytes(), before)
        self.at = T + timedelta(hours=2) - timedelta(minutes=45)
        self.set_responses(self.data)
        health = self.job()
        self.assertEqual(health["phase"], "prematch")
        self.assertEqual(json.loads((self.root / "daily.json").read_text())["skips"], {"revised": 1})

    def test_idle_redoes_the_bet_once_after_a_rule_change(self):
        self.job()
        path = self.root / "giocata.json"
        data = json.loads(path.read_text())
        data["rule"] = 0
        path.write_text(json.dumps(data))
        self.calls.clear()
        self.at = T + timedelta(minutes=10)
        self.assertEqual(self.job()["state"], "idle")
        self.assertEqual(self.calls, [])
        self.assertEqual(json.loads(path.read_text())["rule"], auto.giocata.RULE)
        before = path.read_bytes()
        self.at = T + timedelta(minutes=20)
        self.assertEqual(self.job()["state"], "idle")
        self.assertEqual(path.read_bytes(), before)  # Same rule: idle writes nothing.

    def test_manual_cycle_never_revises(self):
        health = auto.run(self.root, clock=lambda: self.at, request=self.fetch, schedule_mode="manual")
        self.assertEqual((health["phase"], health["predictions_added"]), ("manual", 1))


if __name__ == "__main__":
    unittest.main()
