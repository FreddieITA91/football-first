import unittest
from ff_reconcile import reconcile

class ReconcileTest(unittest.TestCase):
    def test_sources(self):
        a=dict(competition="it.1",date="2026-01-01",home="A",away="B",score=[1,0],kickoff="2026-01-01T12:00:00+00:00",observed_at="2026-01-01T16:00:00+00:00",provider="a",source="source-a")
        b=dict(a,provider="b",source="source-b")
        self.assertEqual(len(reconcile([a],[b],[])["matches"]),0)
        self.assertEqual(len(reconcile([a],[b],[("a","b")])["matches"]),1)
        self.assertEqual(reconcile([a],[dict(b,score=[2,0])],[("a","b")])["conflicts"],1)
        self.assertEqual(len(reconcile([a],[dict(b,kickoff=None)],[("a","b")])["matches"]),0)
