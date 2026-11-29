"""Provider-neutral prospective enrollment. No source approval is inferred."""
import json
from pathlib import Path
from ff_registry import read,append
from ff_data import timestamp,features
from ff_model import probabilities
from ff_outcomes import join
from ff_freeze import freeze
from ff_calibration import apply

def advance(root, fixtures, history, outcomes, now, approved_pairs):
    root=Path(root)
    data=root/"data"
    auth=json.loads((data/"cohort_authorization.json").read_text())
    if auth.get("cohort")!="FF-P0-C1" or auth.get("authorized") is not True:
        raise ValueError("Cohort not authorized")
    cal=data/"original_observations.jsonl"
    test=data/"holdout_observations.jsonl"
    frozen=data/"calibration_freeze.json"
    originals=read(cal)
    held=read(test)
    if len(originals)>100 or len(held)>100:
        raise ValueError("Cohort capacity exceeded")
    if not approved_pairs:
        return {"added":0,"status":"awaiting_independent_source_approval"}
    matched=join(cal,outcomes)
    if len(matched)==100:
        if any(timestamp(o["observed_at"])>now for o in outcomes):
            raise ValueError("Future outcome evidence")
        item=freeze(frozen,matched,now)
        target=test
    else:
        if held or frozen.exists():
            raise ValueError("Premature holdout")
        item=None
        target=cal
    existing=read(target)
    seen={e["body"]["id"] for e in originals+held}
    added=0
    cutoff=now.isoformat()
    for m in sorted(fixtures,key=lambda r:(timestamp(r["kickoff"]),r["id"])):
        if added>=min(10,100-len(existing)):
            break
        if m["id"] in seen or m.get("status")!="SCHEDULED" or timestamp(m["kickoff"])<=now or timestamp(m["observed_at"])>now:
            continue
        if not m.get("source") or not m.get("provider"):
            continue
        if m["provider"] not in {p for pair in approved_pairs for p in pair}:
            continue
        if existing and (timestamp(m["kickoff"]),m["id"]) <= (timestamp(existing[-1]["body"]["kickoff"]),existing[-1]["body"]["id"]):
            continue
        try:
            f=features(m,history,cutoff)
        except ValueError:
            continue
        p=probabilities(f["home_scored"],f["away_conceded"],f["away_scored"],f["home_conceded"])
        body=dict(id=m["id"],cohort=auth["cohort"],version="FF-P0",kickoff=m["kickoff"],prediction_at=cutoff,features=f,probabilities=p,source=m["source"],provider=m["provider"],competition=m["competition"],season=m["season"],home=m["home"],away=m["away"],source_observed_at=m["observed_at"],history_sources=sorted({r["source"] for r in history if r["id"] in f["history_ids"]}))
        if item:
            body.update(freeze_hash=item["hash"],calibrated_probability=apply(p["total_ge_3"],item["body"]["parameters"]))
        append(target,body)
        seen.add(m["id"])
        added+=1
    return {"added":added,"status":"holdout" if item else "calibration"}
