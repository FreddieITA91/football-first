"""Block M: private consolidated read-only acceptance, never authorization."""
import argparse
from datetime import datetime, timezone
import json
import os

from ff_anchor_audit import HEX
from ff_operations import (anchor, backup_root, locked_state, _preflight_locked)
from ff_private_runner import current
from ff_recovery import drill
from ff_timestamp_verify import _audit_locked


def inspect(state, evidence=None, backup=None, scratch=None, expected_digest=None,
            now=None):
    """Run on a stopped private service; no external calls or live ledger writes."""
    now = now or datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise ValueError("Timezone required")
    if any(x is not None for x in (backup, scratch, expected_digest)):
        if not (backup and scratch and isinstance(expected_digest, str)
                and HEX.fullmatch(expected_digest)):
            raise ValueError("Backup, scratch and independent digest required together")
    with locked_state(state) as root:
        paths = [root]
        for path in (evidence, backup, scratch):
            if path is not None:
                folder = backup_root(path)
                if any(folder == p or folder in p.parents or p in folder.parents
                       for p in paths):
                    raise ValueError("All directories must be disjoint")
                paths.append(folder)
        gen = current(root)
        pre = _preflight_locked(root, now)
        blockers = list(pre["blockers"])
        count = pre["calibration"] + pre["holdout"]
        if not count:
            blockers.append("no_prospective_observations")
        coverage = None
        if evidence is not None:
            coverage = _audit_locked(root, evidence, now, True, True, True)
            if sum(x["observations"] for x in coverage["coverage"].values()) != count:
                raise ValueError("Audit and preflight counts differ")
        complete = bool(coverage and coverage["all_tokens_cryptographically_verified"]
                        and coverage["all_query_responses_verified"]
                        and coverage["revocation_checked"]
                        and coverage["review_declarations_checked"])
        if not complete:
            blockers.append("strict_timestamp_coverage_incomplete")
        recovered = False
        if backup is not None:
            if gen is None or anchor(gen) != expected_digest:
                raise ValueError("Backup must match current committed generation")
            restored = drill(backup, scratch, expected_digest)
            if (restored["calibration"], restored["holdout"]) != (
                    pre["calibration"], pre["holdout"]):
                raise ValueError("Restored cohort counts differ")
            recovered = restored["rehearsal_passed"] is True
        if not recovered:
            blockers.append("current_generation_restore_not_rehearsed")
        return {
            "cohort": "FF-P0-C1",
            "calibration": pre["calibration"], "holdout": pre["holdout"],
            "local_preflight_passed": pre["local_checks_passed"],
            "strict_timestamp_checks_passed": complete,
            "current_generation_restore_rehearsed": recovered,
            "local_acceptance_checks_passed": not blockers,
            "local_blockers": blockers,
            "external_prerequisites": [
                "actual_source_licensing_and_independence",
                "actual_authority_and_reviewer_authentication",
                "reviewed_host_storage_egress_and_scheduler",
                "independently_retained_backup_digest",
                "independent_scientific_audit"
            ],
            "external_controls_verified": False,
            "enrollment_authorized": False,
            "scientific_validation": False,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True)
    parser.add_argument("--evidence")
    parser.add_argument("--backup")
    parser.add_argument("--scratch")
    parser.add_argument("--expected-digest")
    parser.add_argument("--require-local-complete", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    result = inspect(args.state, args.evidence, args.backup, args.scratch,
                     args.expected_digest)
    print(json.dumps(result, sort_keys=True))
    return 2 if args.require_local_complete and not result["local_acceptance_checks_passed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
