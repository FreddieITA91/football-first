"""Fail-closed prospective admission. Review references are not external proof."""
import json
from pathlib import Path
from ff_data import timestamp
from ff_registry import read, digest

def eligible_rows(rows, policy, now):
    dates = {}
    providers = {p["provider"]: timestamp(p["approved_at"]) for p in policy["providers"]}
    for pair in policy["pairs"]:
        approved = timestamp(pair["approved_at"])
        if approved <= now:
            for name in pair["providers"]:
                date = max(approved, providers[name])
                dates[name] = min(dates.get(name, date), date)
    selected = []
    for row in rows:
        try:
            observed = timestamp(row["observed_at"])
            if dates[row["provider"]] <= observed <= now:
                selected.append(row)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return selected

def registry_ready(root, now, hosted=False):
    """Hosted ephemeral checkouts cannot silently enroll local-only records."""
    data = Path(root) / "data"
    path = data / "persistence_approval.json"
    if hosted:
        return False, "hosted_persistence_not_configured"
    if not path.is_file():
        return False, "awaiting_persistence_approval"
    try:
        policy = json.loads(path.read_text())
        if (policy["cohort"] != "FF-P0-C1" or policy["mode"] != "durable_local"
                or policy["approved"] is not True
                or not isinstance(policy["review_ref"], str) or not policy["review_ref"].strip()
                or timestamp(policy["approved_at"]) > now):
            return False, "invalid_persistence_approval"
        for name in ("original_observations.jsonl", "holdout_observations.jsonl"):
            read(data / name)
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        return False, "invalid_persistence_or_ledger"
    return True, "local_persistence_reviewed"

def reviewed_outcomes(root, candidates, now):
    """Only explicit reviewed evidence can enter scientific joins; never rewrite outcomes."""
    data = Path(root) / "data"
    path = data / "verified_outcomes.json"
    if not path.exists():
        return []
    rows = json.loads(path.read_text())
    lookup = {r["id"]: r for r in candidates}
    approved = []
    seen = set()
    for row in rows:
        candidate = lookup.get(row["id"])
        if (row["id"] in seen or candidate is None
                or row.get("candidate_hash") != digest(candidate)
                or not isinstance(row.get("review_ref"), str) or not row["review_ref"].strip()
                or not timestamp(candidate["observed_at"]) <= timestamp(row["reviewed_at"]) <= now
                or any(row.get(k) != candidate.get(k) for k in (
                    "kickoff", "score", "status", "outcome_verified", "observed_at",
                    "verification_sources", "verification_providers", "evidence_hashes", "policy_hash"))):
            raise ValueError("Unreviewed, conflicting or duplicate scientific outcome")
        seen.add(row["id"])
        approved.append(row)
    return approved
