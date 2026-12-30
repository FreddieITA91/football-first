from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo
from ff_daily import SCHEMA, METHOD, evaluate, run, keep_morning_pick, stat_value

T = datetime(2026, 12, 3, 10, tzinfo=timezone.utc)
SOURCES = {"fixtures": ["fixture"], "alpha": ["result"], "beta": ["result"],
           "book": ["market"], "stats": ["tactical"], "club": ["news"]}


def dt(t):
    return t.isoformat()


def evidence(provider, key, time):
    return dict(provider=provider, observed_at=dt(time), source_ref=f"https://{provider}.example/{key}",
                payload_hash=sha256(f"{provider}/{key}/{dt(time)}".encode()).hexdigest())


def fixture(key, kickoff, home, away):
    return dict(match_id=key, kickoff=dt(kickoff), home=home, away=away, competition="BL1", season="2026")


def result(f, provider, at, score=None):
    k = datetime.fromisoformat(f["kickoff"])
    return {**f, **evidence(provider,f["match_id"],at), "actual_kickoff":dt(k+timedelta(seconds=10)),
            "final_at":dt(k+timedelta(minutes=110)), "score":score or [2,1], "status":"FINISHED"}


class Daily(unittest.TestCase):
    def setUp(self):
        # These fixtures use an isolated temporary store and no live transport.
        env=patch.dict("os.environ",{"GITHUB_ACTIONS":"false"})
        env.start()
        self.addCleanup(env.stop)
        handle=tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root=Path(handle.name)
        self.write("source-policy.json",{"mode":"shadow_only","sources":[
            {"provider":p,"origin_group":p,"approved_at":dt(T-timedelta(days=60)),
             "uses":roles,"review_ref":f"synthetic-{p}"} for p,roles in SOURCES.items()]})

    def write(self, name, value):
        p=self.root/name
        p.write_text(json.dumps(value))
        p.chmod(0o600)

    def inputs(self):
        f=fixture("future",T+timedelta(hours=2),"h","a")
        past=[]
        tactical=[]
        for i in range(6):
            row=fixture(f"m{i}",T-timedelta(days=i+1),"h" if i<3 else "v", "a" if i>=3 else "w")
            for provider in ("alpha","beta"):
                past.append(result(row,provider,T-timedelta(minutes=2)))
            tactical.append({**row,**evidence("stats",row["match_id"],T-timedelta(hours=1)),
                             "final_at":past[-1]["final_at"],"metrics":{"xg":[1.7,.8],"corners":[4,2]}})
        q=[{**evidence("book",f"future-{book}-{h}",T-timedelta(hours=h)), **f,
            "bookmaker":book,"market":"1X2_FT","decimal":[2+h/10,3.4,3.6]} for h in (1,3) for book in ("a","b")]
        n={**evidence("club","absence",T-timedelta(hours=2)),"match_id":"future","team":"h",
           "kind":"injury","summary":"Synthetic confirmed absence","player":"player-x"}
        coverage=[{**evidence("fixtures","coverage",T),"competition":"BL1","day":"2026-12-03","status":"COMPLETE"}]
        return f,{"generated_at":dt(T),"fixture":[{**f,**evidence("fixtures","future",T),"status":"SCHEDULED"}],
                  "result":past,"tactical":tactical,"market":q,"news":[n],"coverage":coverage}

    def test_morning_scan_counts_for_the_whole_rome_day(self):
        """Owner 2026-12-20: a cup scanned in the morning stays scanned at 23:30 Rome (13.5 h later)."""
        f, rows=self.inputs()
        late=T+timedelta(hours=12,minutes=30)
        rows["coverage"].append({**evidence("fixtures","old",T-timedelta(hours=14)),"competition":"PL",
                                 "day":"2026-12-03","status":"COMPLETE"})  # Observed on 2 December: not today's.
        self.write("snapshot.json",{**rows,"generated_at":dt(late)})
        a=run(self.root,late)
        self.assertEqual(a["fully_scanned"],["BL1"])
        self.assertIn("PL",a["missing_or_partial_competitions"])

    def test_scan_compare_and_conflict_with_retries(self):
        f, rows=self.inputs()
        self.write("snapshot.json",rows)
        a=run(self.root,T)
        p=a["predictions_today"][0]
        self.assertEqual(a["predictions_added"],1)
        self.assertEqual(a["fully_scanned"],["BL1"])
        self.assertIn("PL",a["missing_or_partial_competitions"])
        self.assertIn("corners",p["tactical_context"])
        self.assertEqual(p["xg"]["provider"],"stats")
        self.assertNotEqual(p["market"]["movement"],[0,0,0])
        self.assertEqual(set(p["profiles"]),{"base","xg","market","combined","season_1x2","bl1_frequency_goals"})
        self.assertAlmostEqual(p["profiles"]["market"]["home"],p["market"]["fair_1x2"][0])
        self.assertIn("value_rating",p["diagnostics"])
        self.assertNotIn("strength",p["profiles"])  # Fewer than 20 league results.
        self.assertEqual(p["applied"],"market")  # Owner decision 2026-12-14 (ff_daily.OWNER_PROFILE).
        self.assertFalse(p["news_changes_probability"])
        self.assertEqual(run(self.root,T)["predictions_added"],0)
        end=T+timedelta(hours=5)
        rows={"generated_at":dt(end),"result":[result(f,"alpha",end)]}
        self.write("snapshot.json",rows)
        self.assertEqual(run(self.root,end)["unsettled"]["awaiting_verified_result"],1)
        rows["result"]=[result(f,"beta",end)]
        self.write("snapshot.json",rows)
        b=run(self.root,end)
        self.assertEqual(b["scored_history"],1)
        self.assertEqual(b["settled_today"][0]["outcome"],"home")
        self.assertEqual(b["daily_metrics"]["base"]["sample"],1)
        self.assertEqual(b["rule_checks"]["base"]["status"],"insufficient_sample")
        rows["result"]=[result(f,"beta",end+timedelta(minutes=1),[0,2])]
        rows["generated_at"]=dt(end+timedelta(minutes=1))
        self.write("snapshot.json",rows)
        c=run(self.root,end+timedelta(minutes=1))
        self.assertEqual(c["scored_history"],0)
        self.assertEqual(c["quarantined_result_ids"],["future"])
        self.assertEqual(c["predictions_today"][0],p)
        self.assertEqual(json.loads((self.root/"daily.json").read_text()),c)
        text=(self.root/"PRONOSTICI.md").read_text(encoding="utf-8")
        self.assertIn("# Pronostici FootballFirst",text)
        self.assertIn("## Ultimi risultati",text)

    def test_owner_profile_is_applied_once_then_the_rule_runs_from_it(self):
        f, rows=self.inputs()
        self.write("snapshot.json",rows)
        with patch("ff_daily.OWNER_PROFILE",None):
            self.assertEqual(run(self.root,T)["predictions_today"][0]["applied"],"base")
        handle=tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        for name in ("source-policy.json","snapshot.json"):
            (Path(handle.name)/name).write_text((self.root/name).read_text())
            (Path(handle.name)/name).chmod(0o600)
        a=run(Path(handle.name),T)
        self.assertEqual(a["active_profile"],"market")
        self.assertEqual(a["predictions_today"][0]["applied"],"market")
        db=next(Path(handle.name).rglob("*.sqlite3"))
        rows_=sqlite3.connect(db).execute("SELECT profile,decision FROM strategy").fetchall()
        self.assertEqual(len(rows_),1)
        self.assertEqual(rows_[0][0],"market")
        self.assertEqual(json.loads(rows_[0][1])["owner"],"2026-12-14")
        self.assertEqual(run(Path(handle.name),T+timedelta(minutes=5))["active_profile"],"market")
        self.assertEqual(len(sqlite3.connect(db).execute("SELECT * FROM strategy").fetchall()),1)

    def test_reject_future_rows_same_upstream_and_unsafe_path(self):
        f, rows=self.inputs()
        rows["market"][0]["observed_at"]=dt(T+timedelta(minutes=1))
        policy=json.loads((self.root/"source-policy.json").read_text())
        next(p for p in policy["sources"] if p["provider"]=="beta")["origin_group"]="alpha"
        self.write("source-policy.json",policy)
        self.write("snapshot.json",rows)
        r=run(self.root,T+timedelta(minutes=2))
        # Same-origin results give no history; the remaining valid quotes allow a market-only forecast.
        self.assertEqual(r["predictions_added"],1)
        self.assertEqual(r["rejected_input_rows"],{"market":1})
        self.assertEqual(r["skips"]["market_only_forecast"],1)
        self.assertEqual(r["predictions_today"][0]["applied"],"market_only")
        (self.root/"snapshot.json").chmod(0o644)
        with self.assertRaises(ValueError):
            run(self.root,T)
        with patch.dict("os.environ",{"GITHUB_ACTIONS":"true"}), self.assertRaises(ValueError):
            run(self.root,T)

    def test_revision_requires_improvement_on_both_time_windows(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript(SCHEMA)
            final={}
            for i in range(64):
                k=T-timedelta(days=1+i//8)
                f=fixture(f"m{i}",k,"h","a")
                f.update(issued=dt(k-timedelta(hours=2)),applied="base",pick="away",
                         profiles={p:dict(home=h,draw=.2,away=.8-h,total_ge_3=.4,both_score=.4)
                                   for p,h in (("base",.2),("xg",.6))})
                db.execute("INSERT INTO forecasts VALUES (?,?,?,?)",(f["match_id"],f["kickoff"],f["issued"],json.dumps(f)))
                final[f["match_id"]] = {**f,"score":[1,0],"actual_kickoff":f["kickoff"]}
            settled,_,checks,chosen=evaluate(db,final,set(),"base",T-timedelta(days=10),T,ZoneInfo("Europe/Rome"))
            self.assertEqual((len(settled),checks["xg"]["matched_per_window"],chosen),(64,[32,32],"xg"))
            for k in range(32):
                final[f"m{k}"]["score"]=[0,1]
            self.assertEqual(evaluate(db,final,set(),"base",T-timedelta(days=10),T,ZoneInfo("Europe/Rome"))[-1],"base")
            self.assertEqual(evaluate(db,final,set(),"base",T-timedelta(hours=3),T,ZoneInfo("Europe/Rome"))[-1],"base")

    def relaxed(self, history, scoring):
        policy=json.loads((self.root/"source-policy.json").read_text())
        policy["result_min_origins"]={"history":history,"scoring":scoring}
        self.write("source-policy.json",policy)

    def single_origin_inputs(self):
        f, rows=self.inputs()
        rows["result"]=[{**r,"timing":"scheduled_estimate"} for r in rows["result"] if r["provider"]=="alpha"]
        return f, rows

    def test_strict_default_ignores_single_origin_history(self):
        f, rows=self.single_origin_inputs()
        rows["market"]=[]  # Without a market there is no market-only fallback either.
        self.write("snapshot.json",rows)
        a=run(self.root,T)
        self.assertEqual(a["predictions_added"],0)
        self.assertEqual(a["skips"]["insufficient_verified_history"],1)
        self.assertEqual(a["history_results"],0)

    def test_relaxed_single_origin_history_and_scoring(self):
        self.relaxed(1,1)
        f, rows=self.single_origin_inputs()
        self.write("snapshot.json",rows)
        a=run(self.root,T)
        self.assertEqual(a["predictions_added"],1)
        self.assertEqual(a["single_origin_history"],6)
        end=T+timedelta(hours=5)
        late={**result(f,"alpha",end),"timing":"scheduled_estimate"}
        self.write("snapshot.json",{"generated_at":dt(end),"result":[late]})
        b=run(self.root,end)
        self.assertEqual(b["scored_history"],1)
        self.assertEqual(b["settled_today"][0]["result_providers"],["alpha"])
        # An unchanged estimate seen again is not re-stamped as new evidence.
        later=end+timedelta(minutes=30)
        self.write("snapshot.json",{"generated_at":dt(later),"result":[{**late,**evidence("alpha","future",later)}]})
        run(self.root,later)
        db=sqlite3.connect(self.root/"shadow.sqlite3")
        count=db.execute("SELECT count(*) FROM evidence WHERE kind='result' AND id='future'").fetchone()[0]
        db.close()
        self.assertEqual(count,1)

    def test_relaxed_history_still_needs_two_origins_to_score(self):
        self.relaxed(1,2)
        f, rows=self.single_origin_inputs()
        self.write("snapshot.json",rows)
        self.assertEqual(run(self.root,T)["predictions_added"],1)
        end=T+timedelta(hours=5)
        self.write("snapshot.json",{"generated_at":dt(end),"result":[{**result(f,"alpha",end),"timing":"scheduled_estimate"}]})
        b=run(self.root,end)
        self.assertEqual(b["scored_history"],0)
        self.assertEqual(b["unsettled"]["awaiting_verified_result"],1)
        self.write("snapshot.json",{"generated_at":dt(end),"result":[{**result(f,"beta",end,[2,1]),"timing":"scheduled_estimate"}]})
        self.assertEqual(run(self.root,end)["scored_history"],1)

    def test_invalid_origin_rule_rejected(self):
        self.relaxed(0,1)
        f, rows=self.inputs()
        self.write("snapshot.json",rows)
        with self.assertRaisesRegex(ValueError,"result_min_origins"):
            run(self.root,T)

    def test_revision_keeps_morning_pick_unless_price_moved_against_it(self):
        def body(p_home, chosen):
            return {"applied": "base", "profiles": {"base": {"home": .4, "draw": .3, "away": .3},
                    "market": {"home": p_home, "draw": .25, "away": .75 - p_home}},
                    "markets": {"goals": {"goals_over_2.5": .55},
                                "selection": {"chosen": {"key": chosen, "side": "yes"}, "strong": False, "alternatives": []}}}
        early = body(.60, "home")
        self.assertEqual(keep_morning_pick(early, body(.61, "goals_over_2.5"))["chosen"]["key"], "home")
        self.assertIsNone(keep_morning_pick(early, body(.55, "goals_over_2.5")))  # Moved 5 points against.
        self.assertIsNone(keep_morning_pick(early, body(.50, "home")))  # Same pick: nothing to keep.
        # A morning forecast from an older probability method keeps nothing; same method keeps as before.
        revised = {**body(.61, "goals_over_2.5"), "method": METHOD}
        self.assertIsNone(keep_morning_pick(early, revised))
        self.assertEqual(keep_morning_pick({**early, "method": METHOD}, revised)["chosen"]["key"], "home")

    def test_morning_pick_not_playable_is_not_kept(self):
        def body(key, **flag):
            return {"profiles": {"market": {"home": .6, "draw": .2, "away": .2}}, "applied": "market", "method": METHOD,
                    "markets": {"selection": {"chosen": {"key": key, "side": "yes"}, **flag}}}
        new = body("goals_over_2.5", playable=True)
        self.assertIsNone(keep_morning_pick(body("home", playable=False), new))
        self.assertIsNone(keep_morning_pick(body("home"), new))  # Issued before the rule.
        self.assertTrue(keep_morning_pick(body("home", playable=True), new)["playable"])
        kept = keep_morning_pick(body("home", playable=False), body("goals_over_2.5", playable=False))
        self.assertEqual((kept["chosen"]["key"], kept["playable"]), ("home", False))

    def test_disagreeing_stat_sources_settle_on_the_preferred_one(self):
        couk = {"provider": "football-data-co-uk", "metrics": {"shots": [12, 9]}}
        bsd = {"provider": "bzzoiro-sports-data", "metrics": {"shots": [13, 9], "xg": [1.2, 0.8]}}
        self.assertEqual(stat_value([bsd], "shots"), [13, 9])
        self.assertEqual(stat_value([bsd, couk], "shots"), [12, 9])
        self.assertEqual(stat_value([bsd, dict(bsd, metrics={"shots": [14, 9]})], "shots"), None)

    def test_prematch_window_covers_today_and_tomorrow(self):
        # T is 11:00 in Rome: 10 h is tonight, 30 h tomorrow afternoon, 36.5 h tomorrow at 23:30
        # (listed but beyond the window), 40 h the day after (not listed).
        for hours, issued in ((10, 1), (30, 1), (36.5, 0)):
            with self.subTest(hours=hours):
                for name in ("shadow.sqlite3", "daily.json"):
                    (self.root/name).unlink(missing_ok=True)
                f, rows=self.inputs()
                kickoff=dt(T+timedelta(hours=hours))
                rows["fixture"]=[{**r,"kickoff":kickoff} for r in rows["fixture"]]
                self.write("snapshot.json",rows)
                report=run(self.root,T)
                self.assertEqual(report["predictions_added"],issued)
                if not issued:
                    self.assertEqual(report["skips"]["deferred_prematch_window"],1)
        for name in ("shadow.sqlite3", "daily.json"):
            (self.root/name).unlink(missing_ok=True)
        f, rows=self.inputs()
        rows["fixture"]=[{**r,"kickoff":dt(T+timedelta(hours=40))} for r in rows["fixture"]]
        self.write("snapshot.json",rows)
        report=run(self.root,T)
        self.assertEqual((report["calendar_count"],report["predictions_added"]),(0,0))

    def test_early_forecast_is_revised_once_and_both_are_scored(self):
        kickoff=T+timedelta(hours=30)  # Tomorrow in Rome.
        f, rows=self.inputs()
        f={**f,"kickoff":dt(kickoff)}
        rows["fixture"]=[{**r,"kickoff":dt(kickoff)} for r in rows["fixture"]]
        rows["market"]=[{**q,"kickoff":dt(kickoff)} for q in rows["market"]]
        self.write("snapshot.json",rows)
        a=run(self.root,T)
        self.assertEqual(a["predictions_added"],1)
        db=sqlite3.connect(self.root/"shadow.sqlite3")
        first=json.loads(db.execute("SELECT body FROM forecasts").fetchone()[0])
        db.close()
        self.assertNotIn("early",first)
        # Eight hours later the forecast is still more than 12 h away: no revision yet.
        mid=T+timedelta(hours=8)
        self.write("snapshot.json",{**rows,"generated_at":dt(mid),
                                    "fixture":[{**rows["fixture"][0],**evidence("fixtures","future",mid)}]})
        self.assertEqual(run(self.root,mid)["skips"],{"already_issued":1})
        later=T+timedelta(hours=20)
        quotes=[{**evidence("book",f"late-{b}",later-timedelta(minutes=30)),**f,"bookmaker":b,
                 "market":"1X2_FT","decimal":[1.6,4.0,5.5]} for b in ("a","b")]
        self.write("snapshot.json",{**rows,"generated_at":dt(later),"market":quotes,
                                    "fixture":[{**rows["fixture"][0],**evidence("fixtures","future",later)}]})
        b=run(self.root,later)
        self.assertEqual((b["predictions_added"],b["skips"]),(0,{"revised":1}))
        db=sqlite3.connect(self.root/"shadow.sqlite3")
        issued, body=db.execute("SELECT issued,body FROM forecasts").fetchone()
        db.close()
        revised=json.loads(body)
        self.assertEqual(issued,dt(later))
        self.assertEqual(revised["early"]["issued"],first["issued"])
        self.assertEqual(revised["early"]["profiles"],first["profiles"])
        self.assertNotEqual(revised["profiles"]["market"],first["profiles"]["market"])
        self.assertEqual(run(self.root,later+timedelta(minutes=5))["skips"],{"already_issued":1})
        page=(self.root/"PRONOSTICI.md").read_text(encoding="utf-8")
        self.assertIn("Rivisto il",page)
        end=kickoff+timedelta(hours=3)
        self.write("snapshot.json",{"generated_at":dt(end),
                                    "result":[result(f,"alpha",end,[0,1]),result(f,"beta",end,[0,1])]})
        c=run(self.root,end)
        settled=c["settled_today"][0]
        self.assertEqual(settled["early"]["pick"],first["pick"])
        self.assertEqual(c["revisions"]["settled"],1)
        self.assertAlmostEqual(c["revisions"]["revised_brier"],settled["losses"][settled["applied"]]["brier"])

    def test_over_under_quotes_stored_per_market_and_used_for_totals(self):
        f, rows=self.inputs()
        ou=[{**evidence("book",f"ou-{b}",T-timedelta(minutes=30)),**f,"bookmaker":b,"market":"OU25_FT",
             "decimal":[1.7,2.15]} for b in ("a","b")]
        bad={**ou[0],"decimal":[1.7,2.1,3.0],"payload_hash":sha256(b"bad").hexdigest()}
        rows["market"]+=ou+[bad]
        self.write("snapshot.json",rows)
        r=run(self.root,T)
        self.assertEqual(r["rejected_input_rows"],{"market":1})
        p=r["predictions_today"][0]
        over=(1/1.7)/((1/1.7)+(1/2.15))
        self.assertAlmostEqual(p["profiles"]["market"]["total_ge_3"],over)
        self.assertAlmostEqual(p["diagnostics"]["over25_market"],over)
        self.assertNotEqual(p["profiles"]["base"]["total_ge_3"],over)
        db=sqlite3.connect(self.root/"shadow.sqlite3")
        self.assertEqual(db.execute("SELECT count(*) FROM evidence WHERE kind='market'").fetchone()[0],6)

    def test_secondary_markets_forecast_and_settle(self):
        f, rows=self.inputs()
        for t in rows["tactical"]:
            t["metrics"]["cards"]=[2,1]
        self.write("snapshot.json",rows)
        p=run(self.root,T)["predictions_today"][0]
        m=p["markets"]
        self.assertEqual(m["goals_source"],"market_implied")
        g=m["goals"]
        for key in ("goals_over_0.5","goals_over_4.5","multigol_1-3","multigol_4-6","btts",
                    "home_over_1.5","away_multigol_2-3"):
            self.assertTrue(0<g[key]<1,key)
        self.assertNotIn("home",g)
        self.assertEqual(m["corners"]["provider"],"stats")
        self.assertEqual(m["corners"]["league_matches"],6)  # Under 20: league prior used.
        self.assertIn("corners_over_9.5",m["corners"]["probabilities"])
        self.assertIn("cards_over_4.5",m["cards"]["probabilities"])
        later=T+timedelta(hours=5)
        rows["result"]+=[result(f,provider,later-timedelta(minutes=5),[2,2]) for provider in ("alpha","beta")]
        rows["tactical"].append({**f,**evidence("stats","future",later-timedelta(minutes=5)),
                                 "final_at":rows["result"][-1]["final_at"],
                                 "metrics":{"corners":[7,4],"cards":[3,2]}})
        rows["generated_at"]=dt(later)
        self.write("snapshot.json",rows)
        report=run(self.root,later)
        settled=[r for r in report["settled_recent"] if r["match_id"]=="future"][0]
        losses=settled["market_losses"]
        self.assertAlmostEqual(losses["btts"],(1-g["btts"])**2)
        self.assertAlmostEqual(losses["multigol_4-6"],(1-g["multigol_4-6"])**2)
        self.assertAlmostEqual(losses["goals_over_4.5"],g["goals_over_4.5"]**2)
        self.assertAlmostEqual(losses["corners_over_10.5"],(1-m["corners"]["probabilities"]["corners_over_10.5"])**2)
        self.assertAlmostEqual(losses["away_cards_over_1.5"],(1-m["cards"]["probabilities"]["away_cards_over_1.5"])**2)
        families=report["secondary_markets"]["by_family"]
        self.assertEqual(set(families),{"goals","corners","cards"})
        self.assertEqual(families["corners"]["sample"],len(m["corners"]["probabilities"]))

    def test_market_only_forecast_without_venue_history(self):
        f, rows=self.inputs()
        rows["result"]=[]
        rows["tactical"]=[]
        self.write("snapshot.json",rows)
        report=run(self.root,T)
        p=report["predictions_today"][0]
        self.assertEqual(p["applied"],"market_only")
        self.assertEqual(set(p["profiles"]),{"market_only"})
        self.assertEqual(report["skips"]["market_only_forecast"],1)
        self.assertAlmostEqual(sum(p["profiles"]["market_only"][k] for k in ("home","draw","away")),1)
        self.assertEqual(p["profiles"]["market_only"]["total_ge_3"],.5)  # No league history yet.
        self.assertEqual(p["markets"]["goals_source"],"market_implied")
        self.assertIsNone(p["markets"]["corners"])  # No venue history: no count forecast.
        rows["market"]=[]
        self.root=self.root/"empty"
        self.root.mkdir(mode=0o700)
        self.write("source-policy.json",{"mode":"shadow_only","sources":[
            {"provider":k,"origin_group":k,"approved_at":dt(T-timedelta(days=60)),
             "uses":v,"review_ref":"synthetic"} for k,v in SOURCES.items()]})
        self.write("snapshot.json",rows)
        self.assertEqual(run(self.root,T)["skips"]["insufficient_verified_history"],1)

    def test_strength_and_blend_challengers_with_enough_league_history(self):
        f, rows=self.inputs()
        teams=["h","a","v","w","x","y"]
        n=0
        for i in range(30):
            home, away=teams[i%6], teams[(i+1+i//6)%6]
            if home==away:
                continue
            row=fixture(f"s{i}",T-timedelta(days=40-i),home,away)
            for provider in ("alpha","beta"):
                rows["result"].append(result(row,provider,T-timedelta(minutes=2),[i%3,(i+1)%2]))
            n+=1
        self.assertGreaterEqual(n,20)
        self.write("snapshot.json",rows)
        p=run(self.root,T)["predictions_today"][0]["profiles"]
        self.assertIn("strength",p)
        self.assertAlmostEqual(p["combined"]["home"],.8*p["market"]["home"]+.2*p["blend"]["home"])
        self.assertEqual(p["combined"]["total_ge_3"],p["blend"]["total_ge_3"])
        for k in ("home","draw","away","total_ge_3","both_score"):
            self.assertAlmostEqual(p["blend"][k],(p["base"][k]+p["strength"][k])/2)
        self.assertAlmostEqual(sum(p["strength"][k] for k in ("home","draw","away")),1)
        self.assertEqual(run(self.root,T)["rule_checks"]["blend"]["status"],"insufficient_sample")
