import unittest
from ff_compare import compare
class CoverageTest(unittest.TestCase):
    def test_missing_pair(self):
        a=dict(competition="de.1",date="2026-11-27",home="A",away="B")
        result=compare([a],[dict(a,away="C"),dict(a,home="D")])
        self.assertEqual(result["unmatched_reasons"],{"fixture_pair_missing":1})
    def test_no_shared_source(self):
        a=dict(competition="de.1",date="2026-11-27",home="A",away="B")
        self.assertEqual(compare([a],[])["primary_outside_shared_competitions"],1)
