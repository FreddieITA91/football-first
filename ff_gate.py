import json
from pathlib import Path

def assess(root=Path(".")):
    checks={
        "original_registry_recovered":False,
        "independent_sources_approved":False,
        "verified_outcomes_available":False,
        "permanent_scientific_registry_validated":False,
        "market_archive_approved":False
    }
    inputs={}
    for name in ("source_coverage","secondary_coverage","integration_diagnostics","latest"):
        p=root/"reports"/(name+".json")
        inputs[name]=p.is_file()
    scientific=root/"reports"/"scientific.json"
    evidence=json.loads(scientific.read_text()) if scientific.exists() else {}
    audit=evidence.get("evidence_audit",{})
    measured={"original_records":evidence.get("original_count",0),
              "matched_original_records":evidence.get("matched_count",0),
              "candidate_verified_outcomes":audit.get("candidate_verified_count",0),
              "approved_provider_pairs":audit.get("approved_pairs",0),
              "holdout_verified":evidence.get("holdout",{}).get("verified",0)}
    report={"measured_evidence":measured,"inputs_present":inputs,"checks":checks,"official_enrollment_allowed":False,
            "mode":"exploratory_only","blockers":[k for k,v in checks.items() if not v]}
    out=root/"reports"/"readiness.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2)+"\n")
    return report

if __name__=="__main__":
    print(json.dumps(assess()))
