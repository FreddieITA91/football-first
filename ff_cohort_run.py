import json
import os
from pathlib import Path
from datetime import datetime,timezone
from ff_cohort import advance
from ff_provenance import assess
from ff_data import timestamp
from ff_admission import eligible_rows, registry_ready, reviewed_outcomes

def run(root=Path(".")):
    root=Path(root)
    data=root/"data"
    now=datetime.now(timezone.utc)
    def load(name,default):
        p=data/name
        return json.loads(p.read_text()) if p.exists() else default
    policy=load("source_approvals.json",{"providers":[],"pairs":[]})
    evidence=load("outcome_evidence.json",[])
    verified=assess(policy,evidence)
    pairs=[p["providers"] for p in policy["pairs"] if timestamp(p["approved_at"])<=now]
    candidates=[m for m in verified["matches"] if timestamp(m["observed_at"])<=now]
    outcomes=reviewed_outcomes(root,candidates,now)
    fixtures=load("approved_fixtures.json",[])
    history=load("approved_history.json",[])
    from ff_feed import prepare
    raw=root/".ff_transient"/"secondary.json"
    if raw.exists() and pairs and not fixtures and not history:
        fixtures,history,_=prepare(json.loads(raw.read_text()),now)
    fixtures=eligible_rows(fixtures,policy,now)
    history=eligible_rows(history,policy,now)
    ready,reason=registry_ready(root,now,hosted=os.environ.get("GITHUB_ACTIONS")=="true")
    if not pairs:
        result={"added":0,"status":"awaiting_independent_source_approval"}
    elif not ready:
        result={"added":0,"status":reason}
    else:
        result=advance(root,fixtures,history,outcomes,now,pairs)
    result.update(approved_pairs=len(pairs),fixture_count=len(fixtures),history_count=len(history),
                  candidate_verified_count=len(candidates),reviewed_outcome_count=len(outcomes),
                  persistence_ready=ready,persistence_status=reason)
    out=root/"reports"/"cohort.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))
    return result

if __name__=="__main__":
    run()
