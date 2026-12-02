from datetime import date, datetime, timedelta, timezone
import json
import unittest
from ff_backtest import archive_before, cut, fixtures, loss, predict, prob, replay
from ff_daily_model import forecast, PROFILES
from ff_daily import stamp


DAY = date(2026,1,16)
CURRENT = (DAY,"home","away")


def history():
    return {(DAY-timedelta(days=i),"home",f"h{i}"):(1,0) for i in range(1,13)} | {
            (DAY-timedelta(days=i),f"a{i}","away"):(2,1) for i in range(1,13)}


class BacktestTest(unittest.TestCase):
    def test_strict_snapshot_cutoff_and_future_labels(self):
        before=cut(DAY)-1
        past=history()
        archive={**past,CURRENT:None}
        revisions=[(before,"good",archive),(cut(DAY),"late",{**past,CURRENT:(7,5)})]
        self.assertEqual(archive_before(revisions,DAY)[1],"good")
        row1=replay({CURRENT:(2,1)},revisions)[0][0]
        row2=replay({CURRENT:(0,0)},revisions)[0][0]
        self.assertEqual(row1[2:], row2[2:])
        self.assertNotEqual(row1[1],row2[1])
        self.assertEqual(replay({CURRENT:(2,1)},revisions[1:])[1],{"no_earlier_archive":1})
        self.assertEqual(replay({CURRENT:(2,1)},[(before,"already",{**past,CURRENT:(2,1)})])[1],
                         {"fixture_not_listed_or_already_scored":1})

    def test_same_day_prior_and_future_results_never_become_features(self):
        past=history()
        original=predict(CURRENT,past)
        future={**past, (DAY,"home","late"):(9,9), (DAY+timedelta(days=1),"extra","away"):(12,12)}
        self.assertEqual(original,predict(CURRENT,future))
        entered={**past,CURRENT:(2,1)}
        safe=replay(entered)[0][-1]
        changed={k:(17,1) if k[0]==DAY-timedelta(days=1) else v for k,v in entered.items()}
        self.assertEqual(safe[2],replay(changed)[0][-1][2])
        self.assertAlmostEqual(loss([.4,.6],1)[0],.16)

    def test_explicit_ft_and_identity_required(self):
        def shaped(r):
            return json.dumps({"matches":r}).encode()
        raw={"date":"2025-08-29","team1":"Bayern München","team2":"Werder Bremen","score":[1,2]}
        k,v=list(fixtures(shaped([raw]),"2025-26"))[0]
        self.assertEqual(k[1:],("fc bayern münchen","sv werder bremen"))
        self.assertIsNone(v)
        with self.assertRaises(ValueError):
            list(fixtures(shaped([raw,raw|{"date":"2025-08-30"}]),"2025-26"))
        raw.pop("date")
        self.assertEqual(list(fixtures(shaped([raw]),"2025-26",allow_undated=True)),[])

    def test_same_candidate_as_replay_diagnostic_only_in_bundesliga(self):
        now=datetime.combine(DAY,datetime.min.time(),timezone.utc)
        ko=now+timedelta(hours=1)
        past=history()
        # Introduce a change outside the last eight for the host.
        past[(DAY-timedelta(days=12),"home","h12")]=(7,0)
        rows=[{"match_id":f"id-{i}","competition":"BL1","season":"2025",
               "home":h,"away":a,"score":goals,
               "final_at":datetime.combine(d,datetime.min.time(),timezone.utc).isoformat(),
               "observed_at":datetime.combine(d,datetime.min.time(),timezone.utc).isoformat()}
              for i,((d,h,a),goals) in enumerate(past.items())]
        f={"match_id":"new","competition":"BL1","season":"2025","home":"home","away":"away","kickoff":ko.isoformat()}
        result=forecast(f,rows,[],[],now,stamp)["profiles"]
        expected=(CURRENT,(0,0),predict(CURRENT,past),None,None)
        self.assertEqual(tuple(result["season_1x2"][k] for k in ("home","draw","away")),
                         prob(expected,"1x2","season",None))
        self.assertNotEqual(result["season_1x2"]["home"],result["base"]["home"])
        for k in ("total_ge_3","both_score"):
            self.assertEqual(result["season_1x2"][k],result["base"][k])
        self.assertNotIn("season_1x2",PROFILES)
        self.assertNotIn("bl1_frequency_goals",PROFILES)
        self.assertEqual(result["bl1_frequency_goals"]["both_score"],433/752)
        self.assertEqual(result["bl1_frequency_goals"]["total_ge_3"],467/752)
        self.assertEqual(result["bl1_frequency_goals"]["home"],result["base"]["home"])
        f["competition"]="SA"
        for row in rows:
            row["competition"]="SA"
        self.assertNotIn("season_1x2",forecast(f,rows,[],[],now,stamp)["profiles"])
        self.assertNotIn("bl1_frequency_goals",forecast(f,rows,[],[],now,stamp)["profiles"])
