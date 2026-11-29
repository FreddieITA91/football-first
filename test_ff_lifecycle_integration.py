"""Block D: full synthetic lifecycle through the private transactional runner."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import ff_cohort_run
import ff_private_runner as runner
from ff_holdout import assess as holdout
from ff_provenance import assess
from ff_registry import digest, read


@unittest.skipUnless(os.name == "posix", "POSIX runner")
class SyntheticLifecycle(unittest.TestCase):
    def test_full_lifecycle(self):
        # Artificial time, identities and evidence. Never persisted outside temp.
        start = datetime(2030, 1, 1, tzinfo=timezone.utc)
        approved = (start - timedelta(days=30)).isoformat()
        providers = ("synthetic-a", "synthetic-b")
        policy = {
            "providers": [dict(provider=p, origin_group=p, license_ref="synthetic",
                approval_ref="synthetic", research_use=True, approved_at=approved)
                for p in providers],
            "pairs": [dict(providers=list(providers), independence_ref="synthetic",
                approved_at=approved)],
        }
        def iso(t):
            return t.isoformat()
        def fixture(i):
            return dict(id=f"synthetic-{i:03}", competition="synthetic",
                season="synthetic", home="H", away="A", status="SCHEDULED",
                kickoff=iso(start + timedelta(hours=3*(i+1))),
                observed_at=iso(start), provider=providers[0], source="synthetic")
        fixtures = [fixture(i) for i in range(201)]
        history = [dict(fixtures[0], id=f"synthetic-history-{i}",
                   status="FINISHED", kickoff=iso(start-timedelta(days=i+2)),
                   observed_at=iso(start-timedelta(days=1)), home_goals=i+1,
                   away_goals=i%2) for i in range(3)]
        evidence = []
        reviewed = []
        class Clock(datetime):
            instant = start
            @classmethod
            def now(cls, tz=None):
                return cls.instant.astimezone(tz) if tz else cls.instant.replace(tzinfo=None)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "inputs").mkdir(mode=0o700)
            def put(name, value):
                p = root / "inputs" / name
                p.write_text(json.dumps(value))
                p.chmod(0o600)
            def record_results(first, last):
                for i in range(first, last):
                    f = fixtures[i]
                    kickoff = start + timedelta(hours=3*(i+1))
                    for p in providers:
                        evidence.append(dict(id=f["id"], competition=f["competition"],
                            home_id="H", away_id="A", provider=p,
                            provider_event_id=f"{p}-{i}", source_ref=f"{p}/{i}",
                            payload_hash=digest([p,i]), kickoff=f["kickoff"],
                            final_at=iso(kickoff+timedelta(hours=2)),
                            observed_at=iso(kickoff+timedelta(hours=2)),
                            status="FINISHED", score=[i%4, i%2]))
                candidates = assess(policy, evidence)["matches"]
                known = {r["id"] for r in reviewed}
                for c in candidates:
                    if c["id"] not in known:
                        reviewed.append(dict(c, candidate_hash=digest(c),
                            review_ref="synthetic", reviewed_at=iso(Clock.instant)))
                put("outcome_evidence.json", evidence)
                put("verified_outcomes.json", reviewed)
            with patch.dict(os.environ, {"GITHUB_ACTIONS":"false"}), \
                 patch.object(runner, "datetime", Clock), \
                 patch.object(ff_cohort_run, "datetime", Clock):
                self.assertEqual(runner.run(root)["added"], 0)
                put("source_approvals.json", policy)
                put("approved_fixtures.json", fixtures)
                put("approved_history.json", history)
                self.assertEqual(runner.run(root)["status"], "awaiting_persistence_approval")
                put("persistence_approval.json", dict(cohort="FF-P0-C1", mode="durable_local",
                    approved=True, approved_at=approved, review_ref="synthetic"))
                frozen_bytes = None
                for batch in range(20):
                    Clock.instant = start + timedelta(hours=30*batch+ (2 if batch else 0))
                    if batch:
                        record_results(10*(batch-1), 10*batch)
                    result = runner.run(root)
                    self.assertEqual(result["added"], 10)
                    snapshot = runner.current(root)
                    cal = read(snapshot/"data/original_observations.jsonl")
                    test = read(snapshot/"data/holdout_observations.jsonl")
                    self.assertEqual(len(cal), min(100, 10*(batch+1)))
                    self.assertEqual(len(test), max(0, 10*(batch+1)-100))
                    if batch >= 10:
                        freeze_path = snapshot/"data/calibration_freeze.json"
                        if frozen_bytes is None:
                            frozen_bytes = freeze_path.read_bytes()
                        self.assertEqual(freeze_path.read_bytes(), frozen_bytes)
                        self.assertIsNone(holdout(snapshot)["metrics"])
                    else:
                        self.assertFalse((snapshot/"data/calibration_freeze.json").exists())
                Clock.instant = start+timedelta(hours=602)
                record_results(190,200)
                self.assertEqual(runner.run(root)["added"], 0)
                snapshot = runner.current(root)
                cal = read(snapshot/"data/original_observations.jsonl")
                test = read(snapshot/"data/holdout_observations.jsonl")
                self.assertEqual(len(cal), 100)
                self.assertEqual(len(test), 100)
                self.assertTrue({x["body"]["id"] for x in cal}.isdisjoint(
                    {x["body"]["id"] for x in test}))
                result = holdout(snapshot)
                self.assertEqual(result["status"], "complete_pending_external_audit")
                self.assertFalse(result["official_validation"])
                for kind in ("raw", "calibrated"):
                    metrics = result["metrics"][kind]
                    self.assertEqual(metrics["n"], 100)
                    for key in ("accuracy", "brier", "log_loss", "ece"):
                        self.assertGreaterEqual(metrics[key], 0)
                self.assertEqual((snapshot/"data/calibration_freeze.json").read_bytes(), frozen_bytes)
                # Repeated execution after completion cannot enroll fixture 201.
                self.assertEqual(runner.run(root)["added"], 0)


if __name__ == "__main__":
    unittest.main()
