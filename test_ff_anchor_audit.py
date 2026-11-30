import json
import os
import unittest
from unittest.mock import patch

from ff_anchor_audit import requests, coverage
from ff_data import timestamp
from ff_private_runner import inventory
from ff_registry import append
from test_ff_operations import OperationsTest as BaseOperations

@unittest.skipUnless(os.name == "posix", "POSIX only")
class AnchorAuditTest(unittest.TestCase):
    setUp = BaseOperations.setUp
    snapshot = BaseOperations.snapshot

    def prepare(self):
        gen = self.snapshot()
        self.body = {"id": "synthetic-only", "version": "FF-P0",
                     "prediction_at": "2026-01-01T10:00:00+00:00",
                     "kickoff": "2026-01-01T12:00:00+00:00"}
        h = append(gen / "data/original_observations.jsonl", self.body)
        (gen / "manifest.json").write_text(json.dumps(inventory(gen), sort_keys=True))
        self.now = timestamp("2026-01-01T11:00:00+00:00")
        self.receipts = self.backup / "receipts.json"
        self.row = {"cohort": "FF-P0-C1", "commitment": h,
                    "receipt_sha256": "a" * 64, "authority": "synthetic",
                    "review_ref": "synthetic", "timestamp_at": "2026-01-01T10:10:00Z",
                    "reviewed_at": "2026-01-01T10:30:00Z"}
        return gen, h

    def write(self, rows):
        self.receipts.write_text(json.dumps(rows))
        self.receipts.chmod(0o600)

    def test_digest_only_and_read_only_coverage(self):
        gen, h = self.prepare()
        before = inventory(gen)
        pointer = (self.root / "CURRENT").read_bytes()
        result = requests(self.root, self.now)
        self.assertEqual(result["commitments"], [h])
        self.assertNotIn("synthetic-only", json.dumps(result))
        self.write([self.row])
        audit = coverage(self.root, self.receipts, self.now)
        self.assertTrue(audit["all_receipts_documented"])
        self.assertEqual(audit["coverage"]["calibration"]["reviewed_receipts"], 1)
        self.assertFalse(audit["external_timestamp_verified"])
        self.assertFalse(audit["enrollment_authorized"])
        self.assertFalse(audit["scientific_validation"])
        self.assertEqual(before, inventory(gen))
        self.assertEqual(pointer, (self.root / "CURRENT").read_bytes())

    def test_missing_and_expired(self):
        self.prepare()
        self.write([])
        after = timestamp("2026-01-01T12:00:00Z")
        self.assertEqual(requests(self.root, after)["commitments"], [])
        result = coverage(self.root, self.receipts, after)
        self.assertFalse(result["all_receipts_documented"])
        self.assertEqual(result["coverage"]["calibration"]["missing_after_kickoff"], 1)

    def test_reject_bad_receipts(self):
        self.prepare()
        cases = [[self.row, self.row],
                 [dict(self.row, commitment="b"*64)],
                 [dict(self.row, cohort="FF-P0")],
                 [dict(self.row, timestamp_at="2026-01-01T09:59:59Z")],
                 [dict(self.row, timestamp_at="2026-01-01T12:00:00Z")],
                 [dict(self.row, reviewed_at="2026-01-01T11:00:01Z")],
                 [dict(self.row, reviewed_at="2026-01-01T10:09:59Z")],
                 [dict(self.row, receipt_sha256="bad")],
                 [dict(self.row, review_ref=" ")]]
        for rows in cases:
            with self.subTest(rows=rows):
                self.write(rows)
                with self.assertRaises(ValueError):
                    coverage(self.root, self.receipts, self.now)

    def test_empty_not_complete(self):
        self.receipts = self.backup / "receipts.json"
        self.write([])
        self.assertFalse(coverage(self.root, self.receipts)["all_receipts_documented"])

    def test_overlap_tamper_and_hosted(self):
        gen, _ = self.prepare()
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            with self.assertRaises(ValueError):
                requests(self.root, self.now)
        append(gen / "data/holdout_observations.jsonl", self.body)
        with self.assertRaises(ValueError):
            requests(self.root, self.now)
        (gen / "manifest.json").write_text(json.dumps(inventory(gen), sort_keys=True))
        with self.assertRaises(ValueError):
            requests(self.root, self.now)

    def test_insecure_receipt_file(self):
        self.prepare()
        self.write([self.row])
        self.receipts.chmod(0o644)
        with self.assertRaises(ValueError):
            coverage(self.root, self.receipts, self.now)

if __name__ == "__main__":
    unittest.main()
