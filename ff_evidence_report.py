"""Aggregate local evidence diagnostics only; never opens official enrollment."""
import json
from pathlib import Path
from ff_provenance import assess
from ff_reverse_audit import summary


def run(root=Path(".")):
    data = Path(root) / "data"
    policy_path = data / "source_approvals.json"
    evidence_path = data / "outcome_evidence.json"
    policy = json.loads(policy_path.read_text()) if policy_path.exists() else {"providers": [], "pairs": []}
    evidence = json.loads(evidence_path.read_text()) if evidence_path.exists() else []
    result = assess(policy, evidence)
    count = len(result.pop("matches"))
    return dict(result, candidate_verified_count=count,
                policy_present=policy_path.is_file(), evidence_present=evidence_path.is_file(),
                official_enrollment_allowed=False,
                reverse_audit=summary(data / "reverse_audit.jsonl"))
