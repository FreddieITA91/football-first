import unittest
from ff_normalize import normalize
from ff_compare import compare

class DataRegressionTest(unittest.TestCase):
    def test_unsupported_score_retains_fixture(self):
        source=dict(code="de.1",source="synthetic",observed_at="2026-11-29T10:00:00+00:00",matches=[dict(date="2026-11-28",team1="A",team2="B",score=[2,1])])
        result=normalize([source])
        self.assertEqual(result["rejected"],0)
        self.assertEqual(result["unsupported_score_formats"],{"list":1})
        self.assertIsNone(result["matches"][0]["score"])
        self.assertFalse(result["matches"][0]["outcome_verified"])
    def test_shared_league(self):
        a=dict(competition="de.2",date="2026-11-28",home="A",away="B",score=[2,1])
        self.assertEqual(compare([a],[a])["score_agreement"],1)
        result=compare([a],[dict(a,date="2026-11-29")])
        self.assertEqual(result["unmatched_reasons"],{"date_mismatch":1})
        self.assertEqual(result["official_verified"],0)
