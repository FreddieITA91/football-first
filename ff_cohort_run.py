import json
from pathlib import Path
from datetime import datetime,timezone
from ff_cohort import advance
from ff_provenance import assess
from ff_data import timestamp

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
    # No raw candidate feed is promoted implicitly.
    fixtures=load("approved_fixtures.json",[])
    history=load("approved_history.json",[])
    from ff_feed import prepare
    raw=root/".ff_transient"/"secondary.json"
    if raw.exists() and pairs:
        allowed={provider for pair in pairs for provider in pair}
        candidates, past, _=prepare(json.loads(raw.read_text()),now)
        fixtures=[m for m in candidates if m["provider"] in allowed]
        history=[m for m in past if m["provider"] in allowed]
    result=advance(root,fixtures,history,verified["matches"],now,pairs)
    result.update(approved_pairs=len(pairs),fixture_count=len(fixtures),history_count=len(history),candidate_verified_count=len(verified["matches"]))
    out=root/"reports"/"cohort.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))
    return result

if __name__=="__main__":
    run()
