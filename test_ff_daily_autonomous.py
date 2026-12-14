from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

import ff_daily_autonomous as auto
import ff_daily_odds as odds
import ff_daily_fdcouk as fdcouk
from test_ff_daily import T, dt, evidence, result
import test_ff_daily


class Autonomous(unittest.TestCase):
    def setUp(self):
        env=patch.dict("os.environ",{"GITHUB_ACTIONS":"false","FF_FEED_TEST":"fixture-token"})
        env.start()
        self.addCleanup(env.stop)
        handle=tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root=Path(handle.name)
        self.match, self.data=test_ff_daily.Daily().inputs()
        self.roles={"fixtures":"fixture","alpha":"result","beta":"result",
                    "stats":"tactical","book":"market","club":"news","player":"player"}
        self.config={"mode":"private_autonomous_shadow","target_competitions":["BL1","SA"],
                     "feeds":[{"provider":p,"url":f"https://{p}.example/feed",
                               **({"token_env":"FF_FEED_TEST"} if p=="fixtures" else {})}
                              for p in self.roles]}
        self.write("autonomous.json",self.config)
        self.write("source-policy.json",{"mode":"shadow_only","sources":[
            {"provider":p,"origin_group":p,"approved_at":dt(T-timedelta(days=60)),
             "archive_raw":True,"uses":[role],"review_ref":"synthetic"}
            for p,role in self.roles.items()]})
        self.at=T
        self.responses={}
        self.calls=[]
        self.data["player"]=[{**evidence("player","sample",T-timedelta(hours=1)),
                             **self.match,"team":"h","player":"p1","period_start":dt(T-timedelta(days=30)),
                             "period_end":dt(T-timedelta(days=1)),
                             "metrics":{"goals":3,"xg":2.5,"minutes":390}}]
        self.set_responses(self.data)

    def write(self,name,data):
        auto.json_write(self.root,name,data)

    def set_responses(self,data):
        self.responses={p:{"generated_at":dt(self.at),
                           **{key:[v for v in rows if v["provider"]==p]
                              for key,rows in data.items() if isinstance(rows,list)}}
                        for p in self.roles}

    def fetch(self,url,token):
        provider=url.split("/")[2].split(".")[0]
        self.calls.append((provider,token))
        doc=self.responses[provider]
        if isinstance(doc,Exception):
            raise doc
        return json.dumps(doc).encode()

    def run_job(self):
        return auto.run(self.root,clock=lambda:self.at,request=self.fetch)

    def report(self):
        return json.loads((self.root/"daily.json").read_text())

    def test_end_to_end_and_late_result(self):
        health=self.run_job()
        self.assertIn(("fixtures","fixture-token"),self.calls)
        self.assertEqual(health["predictions_added"],1)
        self.assertEqual(health["state"],"degraded")  # SA missing, not silently 'covered'.
        self.assertEqual(health["missing_or_partial_competitions"],["SA"])
        pre=self.report()["predictions_today"][0]
        self.assertEqual(pre["player_context"][0]["metrics"]["xg"],2.5)
        self.assertFalse(pre["player_changes_probability"])
        self.assertIn("combined",pre["profiles"])
        self.assertEqual(len(list((self.root/"raw-normalized").glob("*.json"))),7)
        self.assertEqual(self.run_job()["predictions_added"],0)
        self.at=T+timedelta(days=1)
        self.set_responses({"result":[result(self.match,"alpha",self.at)]})
        self.assertEqual(self.run_job()["scored_history"],0)
        self.at+=timedelta(minutes=15)
        self.set_responses({"result":[result(self.match,"beta",self.at)]})
        self.assertEqual(self.run_job()["scored_history"],1)
        report=self.report()
        closed=report["recent_days"]["2026-12-03"]
        self.assertEqual(closed["metrics"]["applied"]["sample"],1)
        self.assertEqual(closed["settled"][0]["score"],[2,1])
        self.assertEqual(report["settled_today"],[])
        self.assertEqual(report["active_profile"],"market")  # Owner decision 2026-12-14.

    def test_verified_hosted_cycle_executes_real_engine(self):
        # The wrapper verifies archive identity and permission before setting this flag.
        with patch.dict("os.environ", {"GITHUB_ACTIONS":"true"}):
            with self.assertRaises(ValueError):
                self.run_job()
            self.assertEqual(self.calls, [])
            health=auto.run(self.root, clock=lambda:self.at, request=self.fetch,
                            verified_private_hosted=True)
        self.assertEqual(health["predictions_added"],1)
        self.assertTrue((self.root/"shadow.sqlite3").is_file())
        self.assertTrue((self.root/"autonomous-health.json").is_file())

    def test_failure_isolation_no_old_snapshot_or_late_forecast(self):
        self.responses["fixtures"]["generated_at"]=dt(T-timedelta(hours=3))
        self.responses["stats"]=HTTPError("https://stats.example/feed",429,"limit",{"Retry-After":"1200"},None)
        self.responses["player"]["player"][0]["provider"]="stats"
        health=self.run_job()
        self.assertEqual(health["predictions_added"],0)
        self.assertEqual(health["feeds"]["stats"]["status"],"http_error")
        self.assertEqual(health["feeds"]["player"]["rejected"],{"player":1})
        self.calls=[]
        self.at+=timedelta(minutes=15)
        self.set_responses(self.data)
        self.assertEqual(self.run_job()["feeds"]["stats"]["status"],"backoff")
        self.assertNotIn(("stats",None),self.calls)
        self.at=T+timedelta(hours=2)
        self.set_responses(self.data)
        self.assertEqual(self.run_job()["predictions_added"],0)

    def test_unreviewed_or_public_mode_fails_before_network(self):
        self.config["feeds"][0]["url"]+="?secret=foo"
        self.write("autonomous.json",self.config)
        with self.assertRaises(ValueError):
            self.run_job()
        with patch.dict("os.environ",{"GITHUB_ACTIONS":"true"}), self.assertRaises(ValueError):
            self.run_job()
        self.assertEqual(self.calls,[])


    def test_keyless_csv_odds_feed_is_reviewed_archived_and_used(self):
        kickoff=datetime.fromisoformat(self.match["kickoff"]).astimezone(ZoneInfo("Europe/London"))
        csv=("Div,Date,Time,HomeTeam,AwayTeam,B365H,B365D,B365A,BWH,BWD,BWA\n"
             f"D1,{kickoff:%d/%m/%Y},{kickoff:%H:%M},Home FC,Away FC,2.0,3.6,3.9,2.1,3.5,3.8\n").encode()
        self.config["fdcouk_odds"]={"competitions":["BL1"],"team_aliases":{"BL1":{"Home FC":"h","Away FC":"a"}}}
        self.write("autonomous.json",self.config)
        with patch.object(fdcouk,"get",lambda url:self.fail("network before review")), self.assertRaises(ValueError):
            self.run_job()
        policy=json.loads((self.root/"source-policy.json").read_text())
        policy["sources"].append({"provider":fdcouk.PROVIDER,"origin_group":fdcouk.PROVIDER,"archive_raw":True,
                                  "approved_at":dt(T-timedelta(days=1)),"uses":["market"],"review_ref":"synthetic"})
        self.write("source-policy.json",policy)
        with patch.object(fdcouk,"get",lambda url:csv):
            health=self.run_job()
        self.assertEqual(health["feeds"][fdcouk.PROVIDER]["matched_fixtures"],1)
        self.assertEqual(len(list((self.root/fdcouk.RAW).glob("*.csv"))),1)
        pre=self.report()["predictions_today"][0]
        self.assertEqual(self.report().get("rejected_input_rows"),{})
        self.assertEqual(pre["market"]["provider"],fdcouk.PROVIDER)
        self.assertIn("value_rating",pre["diagnostics"])


    def test_optional_roles_season_results_gate_and_recent_results(self):
        self.config["optional_feed_roles"]=["news","player"]
        self.config["feeds"]=[f for f in self.config["feeds"] if f["provider"] not in ("club","player")]
        self.write("autonomous.json",self.config)
        health=self.run_job()
        self.assertEqual(health["missing_feed_roles"],[])
        self.assertEqual(health["optional_feed_roles"],["news","player"])
        stored=auto.recent_results(self.root,T,"alpha")
        self.assertTrue(stored)
        self.assertEqual(len({r["match_id"] for r in stored}),len(stored))
        self.assertEqual(auto.recent_results(self.root,T,"nobody"),[])
        self.assertEqual(auto.recent_results(self.root,T,"alpha",confirmed_by="beta"),[])
        for bad in (["market"],"news"):
            self.config["optional_feed_roles"]=bad
            self.write("autonomous.json",self.config)
            with self.assertRaises(ValueError):
                self.run_job()
        self.config["optional_feed_roles"]=[]
        self.config["fdcouk_odds"]={"competitions":["BL1"],"results":True,
                                    "team_aliases":{"BL1":{"Home FC":"h","Away FC":"a"}}}
        self.write("autonomous.json",self.config)
        policy=json.loads((self.root/"source-policy.json").read_text())
        policy["sources"].append({"provider":fdcouk.PROVIDER,"origin_group":fdcouk.PROVIDER,"archive_raw":True,
                                  "approved_at":dt(T-timedelta(days=1)),"uses":["market"],"review_ref":"synthetic"})
        self.write("source-policy.json",policy)
        with patch.object(fdcouk,"get",lambda url:self.fail("network before review")), self.assertRaises(ValueError):
            self.run_job()  # Season results need result and tactical use in the policy.


class CardBackfill(unittest.TestCase):
    def test_matches_confirmed_without_cards_are_read_once_more(self):
        import sqlite3
        import ff_daily
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            db = sqlite3.connect(root/"shadow.sqlite3")
            db.executescript(ff_daily.SCHEMA)
            def put(kind, mid, provider, body, observed):
                db.execute("INSERT INTO evidence VALUES (?,?,?,?,?,?)",
                           (kind, mid, provider, observed, "d", json.dumps(body)))
            for i in range(4):
                put("result", f"m{i}", "fd", {"match_id": f"m{i}", "competition": "SA", "season": "2026",
                                              "home": "h", "away": "a", "kickoff": dt(T-timedelta(days=40+i))}, dt(T))
            put("result", "m0", "csv", {}, dt(T))  # Confirmed with cards: done.
            put("tactical", "m0", "csv", {"metrics": {"corners": [1, 2], "cards": [1, 1], "fouls": [9, 12]}}, dt(T))
            put("result", "m1", "csv", {}, dt(T))  # Confirmed before cards were read: once more.
            put("tactical", "m1", "csv", {"metrics": {"corners": [1, 2]}}, dt(T))
            put("result", "m2", "csv", {}, dt(T))  # Confirmed, file had no statistics: done.
            db.commit()
            db.close()
            ids = lambda **kw: sorted(r["match_id"] for r in auto.recent_results(root, T, "fd", **kw))
            self.assertEqual(ids(days=60, confirmed_by="csv"), ["m1", "m3"])
            self.assertEqual(ids(days=14, confirmed_by="csv"), [])
            self.assertEqual(ids(days=60), ["m0", "m1", "m2", "m3"])


class Odds(unittest.TestCase):
    def test_only_exact_regulation_aliases_and_bounded_requests(self):
        _,data=test_ff_daily.Daily().inputs()
        future=data["fixture"][0]
        cfg={"monthly_request_cap":2,"sports":{"BL1":"soccer_test","SA":"soccer_test_two"},
             "region":"eu","team_aliases":{"BL1":{"Home FC":"h","Away FC":"a"},"SA":{}}}
        kickoff=T+timedelta(hours=7)
        future["kickoff"]=dt(kickoff)
        response={"id":"eid","commence_time":dt(kickoff),"sport_key":"soccer_test",
                  "home_team":"Home FC","away_team":"Away FC","bookmakers":[]}
        calls=[]
        time=T
        def fetch(url):
            calls.append(url)
            for book in ("one","two"):
                if not any(row["key"]==book for row in response["bookmakers"]):
                    response["bookmakers"].append({"key":book,"markets":[{"key":"h2h","last_update":dt(time),
                        "outcomes":[{"name":"Home FC","price":2.1},{"name":"Draw","price":4.1},
                                    {"name":"Away FC","price":3.1}]}]})
            return json.dumps([response]).encode()
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            first, meter=odds.collect(root,cfg,[future],"secret",lambda:time,fetch)
            self.assertEqual(len(first),2)
            self.assertEqual(first[0]["decimal"],[2.1,4.1,3.1])
            self.assertNotIn("secret",json.dumps(first))
            self.assertEqual(meter["reserved"],1)
            odds.collect(root,cfg,[future],"secret",lambda:time,fetch)
            time+=timedelta(hours=3)
            second,meter=odds.collect(root,cfg,[future],"secret",lambda:time,fetch)
            self.assertEqual(len(second),2)
            self.assertEqual(len(calls),2)
            self.assertEqual(meter["reserved"],2)
            next_day={**future,"kickoff":dt(kickoff+timedelta(days=1))}
            time+=timedelta(days=1)
            self.assertEqual(odds.collect(root,cfg,[next_day],"secret",lambda:time,fetch)[1]["status"],"quota_reached")
            self.assertEqual(len(calls),2)
            raw=json.dumps([response,{**response,"id":"duplicate"}]).encode()
            self.assertEqual(odds.decode(raw,"BL1","soccer_test",[future],cfg["team_aliases"]["BL1"],T)[0],[])
