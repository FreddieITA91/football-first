"""Generate aggregate research report from verified completed observations."""
import json
from pathlib import Path
from ff_market import benchmark
from ff_metrics import evaluate

def run(root=Path(".")):
    source=root/"data"/"verified_completed.json"
    rows=json.loads(source.read_text()) if source.exists() else []
    valid=[r for r in rows if r.get("status")=="FINISHED" and r.get("outcome_verified") is True]
    report={"status":"research_only","verified_count":len(valid),
            "model":evaluate(valid) if valid else None,
            "market":benchmark(valid),
            "enrollment":"blocked_pending_original_registry",
            "source_status":"local_verified_input_only"}
    out=root/"reports"/"latest.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    return report

if __name__=="__main__":
    print(json.dumps(run(),indent=2))
