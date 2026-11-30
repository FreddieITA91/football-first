"""Block E: local operational checks and verified private snapshot export."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

from ff_admission import registry_ready, eligible_rows, reviewed_outcomes
from ff_data import timestamp
from ff_private_runner import REPO, INPUTS, STATE, current, private_root, sync_dir
from ff_provenance import assess
from ff_registry import read

def private_file(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError("Non-private regular file")
    return path

@contextmanager
def locked_state(path):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise ValueError("Hosted operations disabled")
    root = private_root(path)
    if (root / "inputs").stat().st_uid != os.getuid():
        raise ValueError("Inputs ownership mismatch")
    fd = os.open(root / ".writer.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        s = os.fstat(lock.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
            raise ValueError("Unsafe writer lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield root

def preflight(path, now=None):
    now = now or datetime.now(timezone.utc)
    with locked_state(path) as root:
        generation = current(root)
        orphan = any(p != generation for p in root.glob(".stage-*"))
        if orphan:
            raise ValueError("Unresolved staging directory")
        # Validate a temporary view, never write the research ledger.
        with tempfile.TemporaryDirectory(prefix=".preflight-", dir=root) as tmp:
            view = Path(tmp)
            data = view / "data"
            data.mkdir(mode=0o700)
            if generation:
                for name in STATE:
                    p = generation / "data" / name
                    if p.exists():
                        shutil.copyfile(private_file(p), data / name)
            for name in INPUTS:
                p = root / "inputs" / name
                if p.exists() or p.is_symlink():
                    shutil.copyfile(private_file(p), data / name)
            def load(name, default):
                p = data / name
                return json.loads(p.read_text()) if p.exists() else default
            policy = load("source_approvals.json", {"providers": [], "pairs": []})
            evidence = assess(policy, load("outcome_evidence.json", []))
            pairs = sum(timestamp(p["approved_at"]) <= now for p in policy["pairs"])
            ready, reason = registry_ready(view, now)
            candidates = [m for m in evidence["matches"] if timestamp(m["observed_at"]) <= now]
            outcomes = reviewed_outcomes(view, candidates, now)
            if generation:
                previous = generation / "data/verified_outcomes.json"
                if previous.exists() and any(r not in outcomes for r in json.loads(previous.read_text())):
                    raise ValueError("Previously reviewed outcomes missing or changed")
            counts = {name: len(eligible_rows(load(name, []), policy, now))
                      for name in ("approved_fixtures.json", "approved_history.json")}
            calibration = len(read(data / STATE[0]))
            holdout = len(read(data / STATE[1]))
            blockers = []
            if not pairs:
                blockers.append("independent_source_approval_missing")
            if not ready:
                blockers.append(reason)
            if not counts["approved_fixtures.json"]:
                blockers.append("eligible_fixtures_missing")
            if not counts["approved_history.json"]:
                blockers.append("eligible_history_missing")
            return dict(local_checks_passed=not blockers, blockers=blockers,
                        approved_pairs=pairs, persistence_review_record=ready,
                        eligible_fixtures=counts["approved_fixtures.json"],
                        eligible_history=counts["approved_history.json"],
                        reviewed_outcomes=len(outcomes), calibration=calibration,
                        holdout=holdout, external_controls_verified=False,
                        scientific_validation=False)

def backup_root(path):
    p = Path(path)
    if not p.is_absolute() or p.is_symlink():
        raise ValueError("Explicit absolute backup directory required")
    p = p.resolve(strict=True)
    s = p.stat()
    if not p.is_dir() or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError("Backup directory must be owner-only")
    if p == REPO or REPO in p.parents or p in REPO.parents:
        raise ValueError("Backup must be outside repository")
    return p

def anchor(generation):
    # The manifest covers every file except itself. The digest is an anchor
    # candidate, not an external timestamp or proof of independence.
    return hashlib.sha256((generation / "manifest.json").read_bytes()).hexdigest()

def verify_backup(path, expected_digest):
    root = backup_root(path)
    generation = current(root)
    if generation is None or anchor(generation) != expected_digest:
        raise ValueError("Backup anchor mismatch")
    for name in STATE[:2]:
        read(generation / "data" / name)
    return {"verified": True, "manifest_sha256": expected_digest,
            "external_timestamp_verified": False, "activated": False}

def export_backup(path, destination):
    with locked_state(path) as root:
        dest = backup_root(destination)
        if dest == root or root in dest.parents or dest in root.parents:
            raise ValueError("Backup and live state must be separate")
        if any(dest.iterdir()):
            raise ValueError("Backup destination must be empty")
        generation = current(root)
        if generation is None:
            raise ValueError("No committed generation")
        expected = anchor(generation)
        # Copy under writer lock; failed exports are never activated.
        target = dest / generation.name
        try:
            shutil.copytree(generation, target)
            for p in target.rglob("*"):
                if p.is_file():
                    p.chmod(0o600)
                    with p.open("rb") as f:
                        os.fsync(f.fileno())
                elif p.is_dir():
                    p.chmod(0o700)
            for p in sorted((p for p in target.rglob("*") if p.is_dir()),
                            key=lambda p: -len(p.parts)):
                sync_dir(p)
            sync_dir(target)
            with (dest / "CURRENT").open("x") as f:
                f.write(generation.name + "\n")
                f.flush()
                os.fsync(f.fileno())
            sync_dir(dest)
            result = verify_backup(dest, expected)
        except Exception:
            (dest / "CURRENT").unlink(missing_ok=True)
            shutil.rmtree(target, ignore_errors=True)
            sync_dir(dest)
            raise
        return dict(result, separate_device=dest.stat().st_dev != root.stat().st_dev)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("preflight")
    check.add_argument("--state", required=True)
    check.add_argument("--require-ready", action="store_true")
    backup = sub.add_parser("backup")
    backup.add_argument("--state", required=True)
    backup.add_argument("--destination", required=True)
    verify = sub.add_parser("verify-backup")
    verify.add_argument("--destination", required=True)
    verify.add_argument("--expected-digest", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == "preflight":
        result = preflight(args.state)
    elif args.command == "backup":
        result = export_backup(args.state, args.destination)
    else:
        result = verify_backup(args.destination, args.expected_digest)
    print(json.dumps(result, sort_keys=True))
    if args.command == "preflight" and args.require_ready and not result["local_checks_passed"]:
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
