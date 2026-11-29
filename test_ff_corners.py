import unittest
from ff_corners import summarize

class CornerTest(unittest.TestCase):
    def test_coverage(self):
        base=dict(competition="test",status="FINISHED",outcome_verified=True,corner_source="synthetic")
        rows=[dict(base,id="1",corners_total=8,corners_first_half=3,corners_second_half=5),
              dict(base,id="2",corners_total=9,corners_first_half=2,corners_second_half=3),
              dict(base,id="3",corners_total=7,outcome_verified=False),
              dict(base,id="4",corners_total=4)]
        g=summarize(rows)["competitions"]["test"]
        self.assertEqual(g["eligible"],3)
        self.assertEqual(g["inconsistent"],1)
        self.assertEqual(g["total"]["mean"],6)
        self.assertEqual(g["first_half"]["n"],1)
        self.assertEqual(g["total"]["frequency_at_least"]["5"],.5)
    def test_duplicate(self):
        r=dict(id="1",competition="test",status="FINISHED",outcome_verified=True)
        with self.assertRaises(ValueError):
            summarize([r,r])
