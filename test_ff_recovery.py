import os
import unittest
from unittest.mock import patch

from ff_operations import export_backup
from ff_recovery import drill
from ff_registry import append
from ff_private_runner import inventory
from test_ff_operations import OperationsTest as BaseOperations
import json

# Reuse the temporary-state fixture without inheriting its test methods.
@unittest.skipUnless(os.name == "posix", "POSIX only")
class RecoveryTest(unittest.TestCase):
    setUp = BaseOperations.setUp
    snapshot = BaseOperations.snapshot

    def prepare(self):
        gen = self.snapshot()
        append(gen / "data/original_observations.jsonl", {
            "id": "synthetic-only",
            "version": "FF-P0",
            "prediction_at": "2026-01-01T10:00:00+00:00",
            "kickoff": "2026-01-01T12:00:00+00:00",
        })
        (gen / "manifest.json").write_text(json.dumps(inventory(gen), sort_keys=True))
        digest = export_backup(self.root, self.backup)["manifest_sha256"]
        self.scratch = self.root.parent / "scratch"
        self.scratch.mkdir(mode=0o700)
        return gen, digest

    def test_isolated_recovery_preserves_live_and_backup(self):
        gen, digest = self.prepare()
        before = inventory(gen)
        pointer = (self.root / "CURRENT").read_bytes()
        result = drill(self.backup, self.scratch, digest)
        self.assertTrue(result["rehearsal_passed"])
        self.assertEqual(result["calibration"], 1)
        self.assertEqual(result["holdout"], 0)
        self.assertFalse(result["local_checks_passed"])
        self.assertFalse(result["activated"])
        self.assertFalse(result["scientific_validation"])
        self.assertEqual(before, inventory(gen))
        self.assertEqual(before, inventory(self.backup / gen.name))
        self.assertEqual(pointer, (self.root / "CURRENT").read_bytes())
        self.assertFalse(any(self.scratch.iterdir()))

    def test_wrong_anchor_and_tamper(self):
        gen, digest = self.prepare()
        with self.assertRaises(ValueError):
            drill(self.backup, self.scratch, "0" * 64)
        (self.backup / gen.name / "data/extra").write_text("tamper")
        with self.assertRaises(ValueError):
            drill(self.backup, self.scratch, digest)
        self.assertFalse(any(self.scratch.iterdir()))

    def test_nonempty_and_overlapping_scratch_rejected(self):
        _, digest = self.prepare()
        with self.assertRaises(ValueError):
            drill(self.backup, self.backup, digest)
        marker = self.scratch / "keep"
        marker.write_text("unchanged")
        with self.assertRaises(ValueError):
            drill(self.backup, self.scratch, digest)
        self.assertEqual(marker.read_text(), "unchanged")

    def test_hosted_recovery_rejected(self):
        _, digest = self.prepare()
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            with self.assertRaises(ValueError):
                drill(self.backup, self.scratch, digest)

if __name__ == "__main__":
    unittest.main()
