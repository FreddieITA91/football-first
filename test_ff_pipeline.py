import unittest
from ff_pipeline import summarize
from ff_normalize import normalize

class PipelineTest(unittest.TestCase):
    def test_pipeline(self):
        source=dict(code="it.1",source="fixture",observed_at="2026-11-28T20:00:00+00:00",matches=[dict(date="2026-11-27",team1="A",team2="B",score={"ft":[2,1]}),dict(date="2026-11-29",team1="C",team2="D"),dict(date="bad")])
        data=normalize([source])
        self.assertEqual(data["rejected"],1)
        self.assertEqual(len(data["matches"]),2)
        report=summarize(data["matches"])
        self.assertEqual(report["official_observations_added"],0)
        self.assertEqual(report["competitions"]["it.1"]["reported_scores"],1)
        self.assertTrue(report["competitions"]["it.1"]["model_smoke_ok"])
