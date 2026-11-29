"""Private POSIX single-writer runner for FF-P0-C1; no hosted bypass."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from ff_cohort_run import run as cohort_run
from ff_registry import read
from ff_data import timestamp

REPO = Path(__file__).resolve().parent
INPUTS = ("source_approvals.json", "persistence_approval.json",
          "approved_fixtures.json", "approved_history.json",
          "outcome_evidence.json", "verified_outcomes.json")
STATE = ("original_observations.jsonl", "holdout_observations.jsonl",
         "calibration_freeze.json")

def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def inventory(root):
    result = {}
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            raise ValueError("Unsafe snapshot entry")
        if p.is_file() and p != root / "manifest.json":
            result[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result

def current(root):
    pointer = root / "CURRENT"
    if pointer.is_symlink():
        raise ValueError("Unsafe CURRENT")
    if not pointer.exists():
        if any(root.glob("generation-*")):
            raise ValueError("Missing CURRENT: manual recovery required")
        return None
    name = pointer.read_text().strip()
    if not re.fullmatch(r"generation-[0-9a-f]{32}", name):
        raise ValueError("Invalid CURRENT")
    p = root / name
    if p.is_symlink() or not p.is_dir():
        raise ValueError("Missing generation")
    manifest = p / "manifest.json"
    if manifest.is_symlink() or json.loads(manifest.read_text()) != inventory(p):
        raise ValueError("Snapshot integrity failure")
    return p

def private_root(path):
    raw = Path(path)
    if not raw.is_absolute() or raw.is_symlink():
        raise ValueError("Explicit absolute private directory required")
    root = raw.resolve(strict=True)
    if root == REPO or REPO in root.parents or root in REPO.parents:
        raise ValueError("State must be outside the repository")
    if not root.is_dir() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("State directory must be owner-only")
    inbox = root / "inputs"
    if inbox.is_symlink() or not inbox.is_dir() or inbox.stat().st_mode & 0o077:
        raise ValueError("Private inputs directory required")
    return root

def run(path):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise ValueError("Hosted enrollment remains disabled")
    root = private_root(path)
    fd = os.open(root / ".writer.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        old = current(root)
        stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=root))
        try:
            data = stage / "data"
            data.mkdir(mode=0o700)
            shutil.copyfile(REPO / "data/cohort_authorization.json", data / "cohort_authorization.json")
            if old:
                for name in STATE:
                    p = old / "data" / name
                    if p.exists():
                        shutil.copyfile(p, data / name)
            for name in INPUTS:
                p = root / "inputs" / name
                if p.is_symlink():
                    raise ValueError("Symlink input")
                if p.exists():
                    if not p.is_file() or p.stat().st_mode & 0o077:
                        raise ValueError("Input must be a private regular file")
                    shutil.copyfile(p, data / name)
            if old:
                prev = old / "data/verified_outcomes.json"
                if prev.exists():
                    new = data / prev.name
                    if not new.exists():
                        raise ValueError("Reviewed outcomes cannot be removed")
                    before, after = json.loads(prev.read_text()), json.loads(new.read_text())
                    if any(row not in after for row in before):
                        raise ValueError("Reviewed outcomes cannot be rewritten")
            result = cohort_run(stage)
            new_entries = []
            for name in STATE:
                p = data / name
                before = old / "data" / name if old else None
                if before and before.exists():
                    if not p.exists() or not p.read_bytes().startswith(before.read_bytes()):
                        raise ValueError("Existing scientific state changed")
                    if name.endswith(".json") and p.read_bytes() != before.read_bytes():
                        raise ValueError("Frozen coefficients changed")
                if name.endswith(".jsonl"):
                    previous_count = len(read(before)) if before else 0
                    new_entries.extend(read(p)[previous_count:])
            if len(new_entries) != result["added"]:
                raise ValueError("Enrollment count mismatch")
            (stage / "manifest.json").write_text(json.dumps(inventory(stage), sort_keys=True))
            for p in stage.rglob("*"):
                if p.is_file():
                    with p.open("rb") as f:
                        os.fsync(f.fileno())
            for p in sorted((p for p in stage.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
                sync_dir(p)
            sync_dir(stage)
            generation = root / ("generation-" + uuid4().hex)
            os.replace(stage, generation)
            sync_dir(root)
            pointer = root / (".current-" + uuid4().hex)
            try:
                with pointer.open("x") as f:
                    f.write(generation.name + "\n")
                    f.flush()
                    os.fsync(f.fileno())
                if any(timestamp(e["body"]["kickoff"]) <= datetime.now(timezone.utc) for e in new_entries):
                    raise ValueError("Kickoff passed before durable commit")
                os.replace(pointer, root / "CURRENT")
                sync_dir(root)
            finally:
                pointer.unlink(missing_ok=True)
            return result
        finally:
            if stage.exists():
                shutil.rmtree(stage)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    run(args.state)
