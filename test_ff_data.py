import unittest
from ff_data import features
from ff_metrics import evaluate

class DataTest(unittest.TestCase):
    def test_future_excluded(self):
        m=dict(id="target",competition="A",season="1",home="H",away="A",kickoff="2026-12-02T12:00:00+00:00")
        row=dict(id="old",competition="A",season="1",home="H",away="A",kickoff="2026-11-01T12:00:00+00:00",observed_at="2026-11-01T15:00:00+00:00",status="FINISHED",home_goals=2,away_goals=1)
        future=dict(row,id="future",observed_at="2026-12-03T12:00:00+00:00",home_goals=9)
        f=features(m,[row,future],"2026-12-01T12:00:00+00:00",minimum=1)
        self.assertEqual(f["home_scored"],2)
        self.assertEqual(f["history_ids"],["old"])
    def test_metrics(self):
        m=evaluate([dict(id="a",probability=.5,outcome=1)])
        self.assertEqual(m["brier"],.25)
        self.assertAlmostEqual(m["log_loss"],m["baseline_log_loss"])
