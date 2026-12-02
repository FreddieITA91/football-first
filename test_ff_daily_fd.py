from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from zoneinfo import ZoneInfo
from ff_daily_fd import PROVIDER, collect, decode
from ff_daily import run

NOW=datetime(2026,12,3,20,0,tzinfo=timezone.utc)


def json_bytes(x):
    return json.dumps(x).encode()


def entry(code, i, kickoff, status):
    return {"id":i,"competition":{"code":code},"season":{"startDate":"2026-08-01"},
            "utcDate":kickoff.isoformat(),"status":status,"homeTeam":{"id":10},"awayTeam":{"id":11},
            "lastUpdated":NOW.isoformat(),"score":{"fullTime":{"home":4,"away":2}}}


class FootballData(unittest.TestCase):
    def setUp(self):
        # These fixtures use an isolated temporary store and no live transport.
        env=patch.dict("os.environ",{"GITHUB_ACTIONS":"false"})
        env.start()
        self.addCleanup(env.stop)
        handle=tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root=Path(handle.name)
        self.rule={"provider":PROVIDER,"uses":["fixture"],"archive_raw":True,
                   "approved_at":(NOW-timedelta(days=5)).isoformat(),"origin_group":"upstream",
                   "review_ref":"synthetic only","competitions":["BL1","PL"]}
        self.save_policy()

    def save_policy(self):
        p=self.root/"source-policy.json"
        p.write_bytes(json_bytes({"mode":"shadow_only","sources":[self.rule]}))
        p.chmod(0o600)

    def test_calendar_only_no_inferred_result(self):
        rows=[entry("BL1",1,NOW+timedelta(hours=1),"TIMED"),
              entry("BL1",2,NOW+timedelta(hours=3),"TIMED"),
              entry("BL1",3,NOW-timedelta(hours=4),"FINISHED"),
              entry("BL1",4,NOW+timedelta(hours=1),"SCHEDULED")]
        raw=json_bytes({"matches":rows,"resultSet":{"count":4}})
        f,c=decode(raw,"BL1",NOW.date(),NOW,ZoneInfo("Europe/Rome"))
        self.assertEqual([x["match_id"] for x in f],["fd-1"])
        self.assertEqual(c["status"],"PARTIAL")
        self.assertNotIn("score",f[0])

    def test_atomic_snapshot_multiple_competitions_end_to_end_and_backoff(self):
        fetch=Mock(side_effect=[json_bytes({"matches":[entry("BL1",1,NOW+timedelta(hours=1),"TIMED")],
                                             "resultSet":{"count":1}}),
                                json_bytes({"matches":[],"resultSet":{"count":0}})])
        sleep=Mock()
        counts=collect(self.root,True,"private-example",clock=lambda:NOW,fetch=fetch,sleep=sleep)
        self.assertEqual(counts["calendar_matches"],1)
        self.assertEqual(len(list((self.root/"raw-fd").glob("*.json"))),2)
        self.assertIn("dateFrom=2026-12-02&dateTo=2026-12-04",fetch.call_args_list[0].args[0])
        self.assertNotIn("private-example",fetch.call_args_list[0].args[0])
        sleep.assert_called_once_with(6.5)
        with patch.dict("os.environ",{"GITHUB_ACTIONS":"false"}):
            result=run(self.root,NOW)
        self.assertEqual(result["fully_scanned"],["BL1","PL"])
        self.assertEqual(result["skips"]["insufficient_verified_history"],1)
        self.assertEqual(result["predictions_added"],0)
        error=HTTPError("https://example.invalid",429,"limit",{"Retry-After":"3600"},BytesIO())
        fetch=Mock(side_effect=error)
        self.assertEqual(collect(self.root,True,"private-example",clock=lambda:NOW,fetch=fetch)["unavailable"],["BL1","PL"])
        collect(self.root,True,"private-example",clock=lambda:NOW+timedelta(minutes=30),fetch=fetch)
        self.assertEqual(fetch.call_count,1)

    def test_stale_supplement_does_not_block_calendar(self):
        p=self.root/"supplement.json"
        p.write_bytes(json_bytes({"generated_at":(NOW-timedelta(days=2)).isoformat(),"result":[{}]}))
        p.chmod(0o600)
        fetch=Mock(return_value=json_bytes({"matches":[],"resultSet":{"count":0}}))
        result=collect(self.root,True,"private-example",clock=lambda:NOW,fetch=fetch,sleep=Mock())
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(result["supplement"],"stale_or_future")
        self.assertEqual(json.loads((self.root/"snapshot.json").read_text())["result"],[])

    def test_hosted_calendar_refused_before_any_request(self):
        fetch=Mock()
        with patch.dict("os.environ",{"GITHUB_ACTIONS":"true"}), self.assertRaisesRegex(ValueError,"Live calendar is off"):
            collect(self.root,True,"private-example",clock=lambda:NOW,fetch=fetch)
        fetch.assert_not_called()

    def test_no_fetch_without_permission(self):
        fetch=Mock()
        self.rule["archive_raw"]=False
        self.save_policy()
        with self.assertRaises(ValueError):
            collect(self.root,True,"private-example",clock=lambda:NOW,fetch=fetch)
        fetch.assert_not_called()
        self.assertFalse((self.root/"raw-fd").exists())
