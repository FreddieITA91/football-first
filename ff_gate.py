"""Public C1 readiness diagnostics; never grants private enrollment."""
import json
from pathlib import Path


def load(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def authorized(root):
    a = load(Path(root) / "data/cohort_authorization.json")
    return (a.get("cohort") == "FF-P0-C1" and a.get("authorized") is True
            and a.get("model") == "FF-P0"
            and a.get("legacy_count") == 5
            and a.get("legacy_status") == "unrecovered_excluded"
            and a.get("calibration_target") == a.get("holdout_target") == 100)


def assess(root=Path(".")):
    root = Path(root)
    reports = root / "reports"
    evidence = load(reports / "scientific.json")
    cohort = load(reports / "cohort.json")
    audit = evidence.get("evidence_audit", {})
    auth = authorized(root)
    pairs = cohort.get("approved_pairs", audit.get("approved_pairs", 0))
    measured = {"original_records": evidence.get("original_count", 0),
                "matched_original_records": evidence.get("matched_count", 0),
                "candidate_verified_outcomes": audit.get("candidate_verified_count", 0),
                "approved_provider_pairs": pairs,
                "holdout_verified": evidence.get("holdout", {}).get("verified", 0),
                "reviewed_outcomes": cohort.get("reviewed_outcome_count", 0)}
    checks = {
        "new_cohort_authorized": auth,
        "independent_sources_approved": pairs > 0,
        "permanent_scientific_registry_validated": cohort.get("persistence_ready") is True,
        "private_execution_required": False,
    }
    inputs = {name: (reports / (name + ".json")).is_file()
              for name in ("source_coverage", "secondary_coverage",
                           "integration_diagnostics", "latest", "cohort", "scientific")}
    report = {"cohort": "FF-P0-C1", "measured_evidence": measured,
              "inputs_present": inputs, "checks": checks,
              "legacy_registry": {"status": "unrecovered_excluded" if auth else "unresolved",
                                  "recovery_required_for_c1": not auth},
              "verified_outcomes_required_before_first_enrollment": False,
              "market_archive_required_for_c1": False,
              "persistence_status": cohort.get("persistence_status", "not_reported"),
              "official_enrollment_allowed": False, "mode": "exploratory_only",
              "blockers": [k for k, v in checks.items() if not v]}
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "readiness.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    print(json.dumps(assess()))
