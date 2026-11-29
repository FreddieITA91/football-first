import json
import hashlib
from collections import Counter
from datetime import date
from pathlib import Path

def normalize(sources):
    rows={}
    conflicts=set()
    rejected=0
    reasons=Counter()
    score_formats=Counter()
    score_shapes=Counter()
    for source in sources:
        for m in source.get("matches",[]):
            try:
                day=date.fromisoformat(m["date"]).isoformat()
                home,away=m["team1"],m["team2"]
                if not all(isinstance(x,str) and x.strip() for x in (home,away)) or home==away:
                    raise ValueError("Invalid teams")
                key=hashlib.sha256(json.dumps([source["code"],day,home,away]).encode()).hexdigest()
                raw_score=m.get("score")
                if isinstance(raw_score,dict):
                    score=raw_score.get("ft")
                else:
                    score=None
                    if raw_score is not None:
                        score_formats[type(raw_score).__name__]+=1
                        if isinstance(raw_score,list):
                            shape="list:"+str(len(raw_score))+":"+",".join(type(v).__name__ for v in raw_score[:8])
                        else:
                            shape=type(raw_score).__name__
                        score_shapes[source["code"]+":"+shape]+=1
                if score is not None and (not isinstance(score,list) or len(score)!=2 or any(type(x)!=int or x<0 for x in score)):
                    raise ValueError("Invalid score")
                row=dict(id=key,competition=source["code"],date=day,home=home,away=away,
                         kickoff=None,source=source["source"],observed_at=source["observed_at"],
                         status="SCORE_REPORTED" if score is not None else "UNKNOWN",
                         score=score,outcome_verified=False)
                if key in rows and rows[key]!=row:
                    conflicts.add(key)
                rows[key]=row
            except (KeyError,TypeError,ValueError,AttributeError) as exc:
                rejected+=1
                reasons[type(exc).__name__+': '+str(exc)[:100]]+=1
    return {"matches":[rows[k] for k in sorted(rows) if k not in conflicts],
            "rejected":rejected,"conflicts":len(conflicts),"rejection_reasons":dict(reasons),"unsupported_score_formats":dict(score_formats),"unsupported_score_shapes":dict(score_shapes)}

def run(root=Path(".")):
    p=root/"reports"
    result=normalize(json.loads((p/"unverified_source_snapshot.json").read_text()))
    (p/"normalized_unverified.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps({"normalized":len(result["matches"]),"rejected":result["rejected"],"conflicts":result["conflicts"],"rejection_reasons":result["rejection_reasons"],"unsupported_score_shapes":result["unsupported_score_shapes"],"unsupported_score_formats":result["unsupported_score_formats"]}))
if __name__=="__main__":
    run()
