import unittest
from ff_metrics import evaluate

class ExtendedMetricsTest(unittest.TestCase):
    def test_baseline(self):
        rows=[dict(id=str(i),probability=.5,outcome=i%2) for i in range(10)]
        result=evaluate(rows)
        self.assertEqual(result["baseline_difference_ci95"]["brier"],[0,0])
        self.assertEqual(result["accuracy"],.5)
        self.assertEqual(result["ece"],0)
        self.assertEqual(result,evaluate(rows))
    def test_reliability_bounds(self):
        result=evaluate([dict(id="a",probability=.9,outcome=1)])
        lo,hi=result["reliability"][0]["observed_ci95"]
        self.assertTrue(0<=lo<=hi<=1)
        self.assertAlmostEqual(hi,1)
