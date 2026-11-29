import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from ff_admission import eligible_rows, registry_ready, reviewed_outcomes
from ff_registry import digest

NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)
APPROVED = "2026-11-29T00:00:00+00:00"
LATER = "2026-11-29T12:00:00+00:00"
POLICY = {"providers": [{"provider": p, "approved_at": APPROVED} for p in ("a", "b", "c")],
          "pairs": [{"providers": ["a", "b"], "approved_at": LATER}]}

class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "data").mkdir()

    def put(self, name, value):
        (self.root / "data" / name).write_text(json.dumps(value))

    def test_source_approval_before_observation(self):
        rows = [{"provider": p, "observed_at": t} for p,t in (
            ("a", APPROVED), ("a", LATER), ("c", LATER),
            ("b", "2026-12-01T00:00:00+00:00"))]
        self.assertEqual(eligible_rows(rows, POLICY, NOW), [rows[1]])

    def test_persistence_fail_closed(self):
        self.assertFalse(registry_ready(self.root, NOW)[0])
        self.put("persistence_approval.json", {"cohort":"FF-P0-C1", "mode":"durable_local",
            "approved":True, "approved_at":APPROVED, "review_ref":"synthetic"})
        self.assertTrue(registry_ready(self.root, NOW)[0])
        self.assertFalse(registry_ready(self.root, NOW, hosted=True)[0])
        (self.root / "data" / "original_observations.jsonl").write_text("broken")
        self.assertFalse(registry_ready(self.root, NOW)[0])

    def test_review_is_required_and_bound_to_candidate(self):
        candidate = {"id":"synthetic", "kickoff":APPROVED, "score":[1,2],
            "status":"FINISHED", "outcome_verified":True, "observed_at":LATER,
            "verification_sources":["one","two"], "verification_providers":["a","b"],
            "evidence_hashes":["synthetic-a","synthetic-b"], "policy_hash":"synthetic"}
        self.assertEqual(reviewed_outcomes(self.root, [candidate], NOW), [])
        row = dict(candidate, candidate_hash=digest(candidate), review_ref="synthetic",
                   reviewed_at=LATER)
        self.put("verified_outcomes.json", [row])
        self.assertEqual(reviewed_outcomes(self.root, [candidate], NOW), [row])
        for bad in (dict(row, score=[0,0]), dict(row, candidate_hash="wrong"),
                    dict(row, reviewed_at=APPROVED), dict(row, review_ref="")):
            self.put("verified_outcomes.json", [bad])
            with self.assertRaises(ValueError):
                reviewed_outcomes(self.root, [candidate], NOW)
        self.put("verified_outcomes.json", [row,row])
        with self.assertRaises(ValueError):
            reviewed_outcomes(self.root, [candidate], NOW)

if __name__ == "__main__":
    unittest.main()
