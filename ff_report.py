"""Generate aggregate research report from verified completed observations."""
import json
from pathlib import Path
from ff_market import benchmark
from ff_metrics import evaluate
from ff_corners import summarize as summarize_corners

def run(root=Path(".")):
    source=root/"data"/"verified_completed.json"
    rows=json.loads(source.read_text()) if source.exists() else []
    valid=[r for r in rows if r.get("status")=="FINISHED" and r.get("outcome_verified") is True]
    report={"status":"research_only","verified_count":len(valid),
            "model":evaluate(valid) if valid else None,
            "market":benchmark(valid),
            "enrollment":"blocked_pending_original_registry",
            "source_status":"local_verified_input_only"}
    corner_path=root/"data"/"verified_corners.json"
    report["corners"]=summarize_corners(json.loads(corner_path.read_text()) if corner_path.exists() else [])
    report["corner_input_present"]=corner_path.is_file()
    for name in ("source_coverage","secondary_coverage"):
        diagnostic=root/"reports"/(name+".json")
        if diagnostic.exists():
            report[name]=json.loads(diagnostic.read_text())
    normalized=root/"reports"/"normalized_unverified.json"
    if normalized.exists():
        data=json.loads(normalized.read_text())
        report["normalization"]={"count":len(data["matches"]),"rejected":data["rejected"],"conflicts":data["conflicts"],"rejection_reasons":data.get("rejection_reasons",{}),"unsupported_score_formats":data.get("unsupported_score_formats",{})}
    out=root/"reports"/"latest.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    return report

if __name__=="__main__":
    print(json.dumps(run(),indent=2))
