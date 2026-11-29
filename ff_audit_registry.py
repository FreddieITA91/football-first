import json
import os
from pathlib import Path
from ff_registry import digest

def append_run(path,run_id,reports):
    path=Path(path)
    entries=[json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    previous="GENESIS"
    ids=set()
    for entry in entries:
        body=entry["body"]
        if entry["previous"]!=previous or entry["hash"]!=digest({"body":body,"previous":previous}) or body["run_id"] in ids:
            raise ValueError("Audit integrity failure")
        previous=entry["hash"]
        ids.add(body["run_id"])
    body={"run_id":run_id,"reports":{name:digest(value) for name,value in sorted(reports.items())}}
    if run_id in ids:
        existing=next(e["body"] for e in entries if e["body"]["run_id"]==run_id)
        if existing!=body:
            raise ValueError("Conflicting duplicate run evidence")
        return False
    item={"body":body,"previous":previous}
    item["hash"]=digest(item)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(item)+"\n")
        f.flush()
        os.fsync(f.fileno())
    return True

if __name__=="__main__":
    names=("source_coverage","secondary_coverage","comparison","integration_diagnostics","latest","readiness","scientific","catalog","feed","cohort")
    reports={n:json.loads(Path("reports",n+".json").read_text()) for n in names}
    append_run(Path("audit/runs.jsonl"),os.environ["GITHUB_RUN_ID"]+":"+os.environ.get("GITHUB_RUN_ATTEMPT","1"),reports)
