import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from ff_calibration import apply
from ff_freeze import freeze
from ff_holdout import assess
from ff_outcomes import join
from ff_registry import append

# Synthetic fixtures, never written into the research dataset.
class HoldoutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.outcomes = []
        self.cal = self.data / "original_observations.jsonl"
        self.hold = self.data / "holdout_observations.jsonl"

    def record(self, i, hold=False, **changes):
        day = "03" if hold else "01"
        b = dict(id=f"{'h' if hold else 'c'}{i:03}", version="FF-P0",
                 prediction_at=f"2026-01-{day}T11:00:00+00:00",
                 kickoff=f"2026-01-{day}T12:00:00+00:00",
                 probabilities={"total_ge_3": .4})
        if hold:
            b.update(freeze_hash=self.frozen["hash"],
                     calibrated_probability=apply(.4, self.frozen["body"]["parameters"]))
        b.update(changes)
        append(self.hold if hold else self.cal, b)
        self.outcomes.append(dict(id=b["id"], kickoff=b["kickoff"],
                                  observed_at=f"2026-01-{day}T15:00:00+00:00",
                                  score=[2, i % 2], outcome_verified=True,
                                  status="FINISHED", verification_sources=["synthetic-a", "synthetic-b"]))

    def save(self):
        (self.data / "verified_outcomes.json").write_text(json.dumps(self.outcomes))

    def prepare(self):
        for i in range(100):
            self.record(i)
        self.save()
        self.frozen = freeze(self.data / "calibration_freeze.json",
                             join(self.cal, self.outcomes),
                             now=datetime(2026, 1, 2, tzinfo=timezone.utc))

    def test_missing(self):
        self.assertEqual(assess(self.root)["status"], "awaiting_freeze")

    def test_partial_and_complete(self):
        self.prepare()
        for i in range(99):
            self.record(i, True)
        self.save()
        result = assess(self.root)
        self.assertEqual(result["verified"], 99)
        self.assertIsNone(result["metrics"])
        self.record(99, True)
        self.save()
        result = assess(self.root)
        self.assertEqual(result["status"], "complete_pending_external_audit")
        self.assertFalse(result["official_validation"])
        self.assertEqual(result["metrics"]["raw"]["n"], 100)
        self.assertAlmostEqual(result["metrics"]["raw"]["accuracy"], .5)
        self.assertIn("ece", result["metrics"]["calibrated"])

    def test_wrong_freeze(self):
        self.prepare()
        self.record(0, True, freeze_hash="wrong")
        with self.assertRaisesRegex(ValueError, "freeze mismatch"):
            assess(self.root)

    def test_wrong_probability(self):
        self.prepare()
        self.record(0, True, calibrated_probability=.99)
        with self.assertRaisesRegex(ValueError, "probability mismatch"):
            assess(self.root)

    def test_overlap(self):
        self.prepare()
        self.record(0, True, id="c000")
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            assess(self.root)

    def test_before_freeze(self):
        self.prepare()
        self.record(0, True, prediction_at="2026-01-01T11:00:00+00:00")
        with self.assertRaisesRegex(ValueError, "chronology"):
            assess(self.root)

    def test_late_calibration_outcome(self):
        self.prepare()
        self.outcomes[0]["observed_at"] = "2026-01-02T01:00:00+00:00"
        self.save()
        with self.assertRaisesRegex(ValueError, "unavailable at freeze"):
            assess(self.root)

    def test_nonchronological(self):
        self.prepare()
        self.record(2, True)
        self.record(1, True)
        with self.assertRaisesRegex(ValueError, "nonchronological"):
            assess(self.root)
