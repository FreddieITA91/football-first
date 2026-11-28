"""Local append-only ledger; publication requires separate persistence approval."""
import hashlib
import json
import os
from pathlib import Path
from ff_data import timestamp

def digest(record):
    return hashlib.sha256(json.dumps(record,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def read(path):
    path=Path(path)
    entries=[]
    previous="GENESIS"
    ids=set()
    if not path.exists():
        return entries
    for line in path.read_text().splitlines():
        item=json.loads(line)
        body=item["body"]
        if item["previous"]!=previous or digest({"body":body,"previous":previous})!=item["hash"]:
            raise ValueError("Ledger integrity failure")
        if body["id"] in ids:
            raise ValueError("Duplicate ID")
        ids.add(body["id"])
        previous=item["hash"]
        entries.append(item)
    return entries

def append(path,body):
    path=Path(path)
    if timestamp(body["prediction_at"])>=timestamp(body["kickoff"]):
        raise ValueError("Non-prospective observation")
    if body.get("version")!="FF-P0":
        raise ValueError("Unexpected model version")
    entries=read(path)
    if any(e["body"]["id"]==body["id"] for e in entries):
        raise ValueError("Duplicate ID")
    previous=entries[-1]["hash"] if entries else "GENESIS"
    item={"body":body,"previous":previous}
    item["hash"]=digest(item)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(item,allow_nan=False)+"\n")
        f.flush()
        os.fsync(f.fileno())
    return item["hash"]
