import json
import os
from pathlib import Path
from datetime import datetime,timezone
from ff_registry import digest
from ff_calibration import fit
from ff_data import timestamp

def freeze(path,rows,now=None):
    path=Path(path)
    ordered=sorted(rows,key=lambda r:(timestamp(r["kickoff"]),r["id"]))
    if len(ordered)!=100 or len({r["id"] for r in ordered})!=100:
        raise ValueError("Exactly 100 distinct observations required")
    if any(r.get("outcome_verified") is not True or r.get("status")!="FINISHED" or not r.get("original_hash") for r in ordered):
        raise ValueError("Missing original evidence")
    fingerprint=digest(ordered)
    if path.exists():
        item=json.loads(path.read_text())
        if digest(item["body"])!=item["hash"] or item["body"]["cohort_hash"]!=fingerprint:
            raise ValueError("Frozen calibration mismatch")
        return item
    now=now or datetime.now(timezone.utc)
    if any(timestamp(r["kickoff"])>=now for r in ordered):
        raise ValueError("Invalid freeze chronology")
    body={"version":"FF-P0","cohort_hash":fingerprint,"ids":[r["id"] for r in ordered],"frozen_at":now.isoformat(),"parameters":fit(ordered)}
    item={"body":body,"hash":digest(body)}
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("x") as f:
        json.dump(item,f,allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    return item
