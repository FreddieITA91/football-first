import unittest
from datetime import datetime,timezone
from ff_feed import prepare
class FeedTest(unittest.TestCase):
    def test_prepare(self):
        now=datetime(2026,11,29,tzinfo=timezone.utc)
        row=dict(competition="de.1",home="A",away="B",provider="openligadb",source="test",observed_at=now.isoformat(),kickoff="2026-11-30T12:00:00+00:00",score=None)
        f,h,r=prepare([row],now)
        self.assertEqual(len(f),1)
        self.assertEqual(h,[])
        self.assertEqual(prepare([row,row],now)[0],[])
        old=dict(row,kickoff="2026-11-20T12:00:00+00:00",score=[2,1])
        self.assertEqual(prepare([old],now)[1][0]["home_goals"],2)
        self.assertEqual(prepare([dict(old,score=None)],now)[0],[])
    def test_future_observation(self):
        now=datetime(2026,11,29,tzinfo=timezone.utc)
        row=dict(competition="de.1",home="A",away="B",provider="openligadb",source="test",observed_at="2026-12-01T00:00:00+00:00",kickoff="2026-12-02T12:00:00+00:00",score=None)
        self.assertEqual(prepare([row],now)[2]["invalid_row"],1)
