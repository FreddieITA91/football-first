import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from ff_registry import append
from ff_outcomes import join

class OutcomeTest(unittest.TestCase):
    def test_join(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"ledger.jsonl"
            b=dict(id="test",version="FF-P0",prediction_at="2026-01-01T10:00:00+00:00",kickoff="2026-01-01T12:00:00+00:00",probabilities={"total_ge_3":0.4})
            append(p,b)
            r=dict(id="test",status="FINISHED",outcome_verified=True,verification_sources=["a","b"],kickoff=b["kickoff"],observed_at="2026-01-01T15:00:00+00:00",score=[2,1])
            self.assertEqual(join(p,[r])[0]["outcome"],1)
            self.assertEqual(join(p,[dict(r,outcome_verified=False)]),[])
            self.assertEqual(join(p,[dict(r,verification_sources=["a","a"])]),[])
            self.assertEqual(join(Path(d)/"missing",[r]),[])
