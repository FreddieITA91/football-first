import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from ff_evidence_report import run

class EvidenceReportTest(unittest.TestCase):
    def test_missing(self):
        with TemporaryDirectory() as d:
            r = run(Path(d))
            self.assertEqual(r["approved_pairs"],0)
            self.assertEqual(r["candidate_verified_count"],0)
            self.assertEqual(r["reverse_audit"]["cases"],0)
            self.assertFalse(r["official_enrollment_allowed"])
