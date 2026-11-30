"""Block G: read-only ex-ante commitment export and reviewed receipt coverage."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re

from ff_data import timestamp
from ff_operations import backup_root, locked_state, private_file
from ff_private_runner import current, STATE
from ff_registry import read

HEX = re.compile(r"[0-9a-f]{64}")

def commitments(root):
    generation = current(root)
    rows = {}
    if generation is None:
        return rows
    ids = set()
    for phase, name in zip(("calibration", "holdout"), STATE[:2]):
        ledger = read(generation / "data" / name)
        if len(ledger) > 100:
            raise ValueError("Cohort capacity exceeded")
        for entry in ledger:
            body = entry["body"]
            if body["id"] in ids or entry["hash"] in rows:
                raise ValueError("Cohort overlap")
            ids.add(body["id"])
            start = timestamp(body["prediction_at"])
            end = timestamp(body["kickoff"])
            if body.get("version") != "FF-P0" or start >= end:
                raise ValueError("Invalid prospective record")
            rows[entry["hash"]] = (phase, start, end)
    return rows

def requests(state, now=None):
    """Return only digests for pending chronological windows, no match metadata."""
    now = now or datetime.now(timezone.utc)
    with locked_state(state) as root:
        rows = commitments(root)
        return {"cohort": "FF-P0-C1", "algorithm": "sha256",
                "commitments": [h for h, (_, start, end) in rows.items()
                                if start <= now < end],
                "external_timestamp_verified": False}

def coverage(state, receipt_file, now=None):
    """Check reviewed declarations, not the authenticity of timestamp tokens."""
    now = now or datetime.now(timezone.utc)
    path = Path(receipt_file)
    if not path.is_absolute():
        raise ValueError("Explicit absolute receipt path required")
    parent = backup_root(path.parent)
    receipts = json.loads(private_file(parent / path.name).read_text())
    if not isinstance(receipts, list):
        raise ValueError("Receipt list required")
    with locked_state(state) as root:
        rows = commitments(root)
        seen = set()
        for row in receipts:
            if not isinstance(row, dict):
                raise ValueError("Invalid receipt")
            h = row.get("commitment")
            if not isinstance(h, str) or h not in rows or h in seen:
                raise ValueError("Unknown or duplicate commitment")
            if row.get("cohort") != "FF-P0-C1":
                raise ValueError("Wrong cohort")
            token_hash = row.get("receipt_sha256")
            if not isinstance(token_hash, str) or not HEX.fullmatch(token_hash):
                raise ValueError("Invalid receipt digest")
            for key in ("authority", "review_ref"):
                if not isinstance(row.get(key), str) or not row[key].strip():
                    raise ValueError("Missing review provenance")
            _, start, end = rows[h]
            issued = timestamp(row["timestamp_at"])
            reviewed = timestamp(row["reviewed_at"])
            if not start <= issued < end or not issued <= reviewed <= now:
                raise ValueError("Receipt chronology invalid")
            seen.add(h)
        counts = {}
        for phase in ("calibration", "holdout"):
            subset = {h for h, (p, _, _) in rows.items() if p == phase}
            counts[phase] = {"observations": len(subset),
                             "reviewed_receipts": len(subset & seen),
                             "missing_receipts": len(subset - seen),
                             "missing_after_kickoff": sum(
                                 rows[h][2] <= now for h in subset - seen)}
        return {"cohort": "FF-P0-C1", "coverage": counts,
                "all_receipts_documented": bool(rows) and len(seen) == len(rows),
                "external_timestamp_verified": False,
                "enrollment_authorized": False,
                "scientific_validation": False}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser("requests")
    export.add_argument("--state", required=True)
    audit = sub.add_parser("coverage")
    audit.add_argument("--state", required=True)
    audit.add_argument("--receipts", required=True)
    audit.add_argument("--require-complete", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    result = (requests(args.state) if args.command == "requests"
              else coverage(args.state, args.receipts))
    print(json.dumps(result, sort_keys=True))
    if args.command == "coverage" and args.require_complete and not result["all_receipts_documented"]:
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
