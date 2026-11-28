"""Exploratory integration only: no prospective enrollment or reconstructed forecasts."""
import json
from pathlib import Path
from collections import defaultdict
from statistics import mean
from ff_model import probabilities

def summarize(rows):
    groups=defaultdict(list)
    for r in rows:
        if r.get("status")=="SCORE_REPORTED" and r.get("score") is not None:
            groups[r["competition"]].append(r["score"])
    result={}
    for code,scores in sorted(groups.items()):
        h=mean(s[0] for s in scores)
        a=mean(s[1] for s in scores)
        p=probabilities(h,h,a,a)
        result[code]={"reported_scores":len(scores),"mean_home_goals":h,"mean_away_goals":a,
                      "model_smoke_ok":abs(p["home"]+p["draw"]+p["away"]-1)<1e-8}
    return {"status":"exploratory_unverified_not_validation","competitions":result,"official_observations_added":0}

def run(root=Path(".")):
    p=root/"reports"
    rows=json.loads((p/"normalized_unverified.json").read_text())["matches"]
    report=summarize(rows)
    (p/"integration_diagnostics.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report))
    return report

if __name__=="__main__":
    run()
