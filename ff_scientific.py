import json
from pathlib import Path
from ff_registry import read
from ff_gate import authorized
from ff_reliability import export
from ff_phase import assess as assess_phase
from ff_outcomes import join
from ff_metrics import evaluate
from ff_calibration_stage import assess
from ff_holdout import assess as assess_holdout
from ff_evidence_report import run as evidence_report

def run(root=Path(".")):
    ledger=root/"data"/"original_observations.jsonl"
    outcomes=root/"data"/"verified_outcomes.json"
    entries=read(ledger)
    rows=json.loads(outcomes.read_text()) if outcomes.exists() else []
    matched=join(ledger,rows)
    result={"original_count":len(entries),"matched_count":len(matched),
            "ledger_present":ledger.is_file(),"outcomes_present":outcomes.is_file(),
            "metrics":evaluate(matched) if matched else None,
            "calibration":assess(matched),
            "holdout":assess_holdout(root),
            "evidence_audit":evidence_report(root),
            "status":"retrospective_only" if matched else "awaiting_original_evidence"}
    result["lifecycle"]=assess_phase(len(entries),len(matched),result["holdout"],result["evidence_audit"],fresh_cohort_authorized=authorized(root))
    if authorized(root) and not entries:
        result["status"]="awaiting_first_prospective_record"
    result["reliability_plots"]=export(result,root/"reports"/"plots")
    p=root/"reports"/"scientific.json"
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print(json.dumps(result))
    return result

if __name__=="__main__":
    run()
