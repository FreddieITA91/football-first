import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from ff_reverse_audit import append, summary, replay


class ReverseAuditTest(unittest.TestCase):
    def setUp(self):
        self.a = dict(id="e1", case_id="c1", stage="identified", model_version="FF-P0",
                      category="methodology", description="synthetic diagnostic",
                      evidence_ref="synthetic", evidence_hash="a"*64,
                      recorded_at="2026-01-01T00:00:00Z")
        self.b = dict(id="e2", case_id="c1", stage="implemented", model_version="FF-P0",
                      candidate_version="FF-P1-test", implementation_hash="b"*64,
                      evidence_ref="synthetic-code", evidence_hash="c"*64,
                      recorded_at="2026-01-02T00:00:00Z")
        self.c = dict(self.b, id="e3", stage="validation_documented",
                      recorded_at="2026-01-03T00:00:00Z",
                      independent_validation_hash="d"*64, validation_ref="synthetic-holdout")

    def test_lifecycle(self):
        with TemporaryDirectory() as d:
            p = Path(d)/"events.jsonl"
            for e in (self.a,self.b,self.c):
                append(p,e)
            self.assertEqual(summary(p)["stages"], {"validation_documented":1})
            self.assertFalse(summary(p)["externally_validated"])
            p.write_text(p.read_text().replace("synthetic diagnostic","changed"))
            with self.assertRaises(ValueError):
                summary(p)

    def test_skip(self):
        with self.assertRaises(ValueError):
            replay([self.a,self.c])

    def test_no_same_version(self):
        with self.assertRaises(ValueError):
            replay([self.a,dict(self.b,candidate_version="FF-P0")])

    def test_variance(self):
        with self.assertRaises(ValueError):
            replay([dict(self.a,category="statistical_variability"),self.b])

    def test_evidence_reuse(self):
        with self.assertRaises(ValueError):
            replay([self.a,self.b,dict(self.c,independent_validation_hash="b"*64)])

    def test_backdate(self):
        with self.assertRaises(ValueError):
            replay([self.a,dict(self.b,recorded_at=self.a["recorded_at"])])

    def test_diagnosis_immutable(self):
        with self.assertRaises(ValueError):
            replay([self.a,dict(self.b,category="data")])
