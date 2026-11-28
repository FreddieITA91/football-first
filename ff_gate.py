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
    report={"inputs_present":inputs,"checks":checks,"official_enrollment_allowed":False,
            "mode":"exploratory_only","blockers":[k for k,v in checks.items() if not v]}
    out=root/"reports"/"readiness.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2)+"\n")
    return report

if __name__=="__main__":
    print(json.dumps(assess()))
