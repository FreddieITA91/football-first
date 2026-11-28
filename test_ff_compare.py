import unittest
from ff_compare import compare
class CompareTest(unittest.TestCase):
    def test_agreement(self):
        a=dict(competition="de.1",date="2026-11-27",home="A",away="B",score=[1,0])
        self.assertEqual(compare([a],[a])["score_agreement"],1)
        self.assertEqual(compare([a],[dict(a,score=[0,1])])["score_conflict"],1)
        self.assertEqual(compare([a],[a,a])["ambiguous"],1)
        self.assertEqual(compare([a],[a])["official_verified"],0)
