"""Block F: isolated, non-activating recovery rehearsal of a private backup."""
import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile

from ff_operations import anchor, backup_root, preflight, verify_backup
from ff_private_runner import INPUTS, STATE, current
from ff_registry import read

def drill(backup, scratch, expected_digest):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise ValueError("Hosted recovery disabled")
    source = backup_root(backup)
    work = backup_root(scratch)
    if source == work or source in work.parents or work in source.parents:
        raise ValueError("Backup and scratch must be disjoint")
    if any(work.iterdir()):
        raise ValueError("Scratch directory must be empty")
    verify_backup(source, expected_digest)
    original = current(source)
    if original is None:
        raise ValueError("No backup generation")
    with tempfile.TemporaryDirectory(prefix="rehearsal-", dir=work) as tmp:
        isolated = Path(tmp)
        inbox = isolated / "inputs"
        inbox.mkdir(mode=0o700)
        target = isolated / original.name
        # The source was checked for unsafe entries. Preserve symlinks if a
        # concurrent change introduces one; verification below rejects them.
        shutil.copytree(original, target, symlinks=True)
        pointer = isolated / "CURRENT"
        pointer.write_text(target.name + "\n")
        pointer.chmod(0o600)
        verify_backup(isolated, expected_digest)
        for p in target.rglob("*"):
            p.chmod(0o700 if p.is_dir() else 0o600)
        target.chmod(0o700)
        for name in INPUTS:
            p = target / "data" / name
            if p.exists():
                if not p.is_file():
                    raise ValueError("Invalid input snapshot entry")
                copy = inbox / name
                shutil.copyfile(p, copy)
                copy.chmod(0o600)
        ledgers = [read(target / "data" / name) for name in STATE[:2]]
        ids = [{e["body"]["id"] for e in ledger} for ledger in ledgers]
        if ids[0] & ids[1] or any(len(x) > 100 for x in ledgers):
            raise ValueError("Invalid cohort separation or capacity")
        # No cohort runner, provider call, new enrollment or activation.
        result = preflight(isolated)
        if [result["calibration"], result["holdout"]] != [len(x) for x in ledgers]:
            raise ValueError("Restored ledger counts differ")
        verify_backup(isolated, expected_digest)
        verify_backup(source, expected_digest)
        if anchor(current(source)) != expected_digest:
            raise ValueError("Source changed during rehearsal")
        report = {
            "rehearsal_passed": True,
            "manifest_sha256": expected_digest,
            "calibration": result["calibration"],
            "holdout": result["holdout"],
            "local_checks_passed": result["local_checks_passed"],
            "blockers": result["blockers"],
            "activated": False,
            "external_timestamp_verified": False,
            "scientific_validation": False,
        }
    return report

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", required=True)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--expected-digest", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(drill(args.backup, args.scratch, args.expected_digest), sort_keys=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
