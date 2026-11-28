"""Offline scientific join. Never reconstruct original predictions."""
from ff_registry import read
from ff_data import timestamp

def join(ledger, outcomes):
    originals=read(ledger)
    index={}
    for row in outcomes:
        if row.get("outcome_verified") is not True or row.get("status")!="FINISHED":
            continue
        if len(set(row.get("verification_sources",[])))<2:
            continue
        if row["id"] in index:
            raise ValueError("Duplicate verified outcome")
        index[row["id"]]=row
    result=[]
    for entry in originals:
        b=entry["body"]
        r=index.get(b["id"])
        if r is None:
            continue
        if timestamp(b["prediction_at"])>=timestamp(b["kickoff"]) or timestamp(r["observed_at"])<=timestamp(b["kickoff"]):
            raise ValueError("Invalid chronology")
        if timestamp(r["kickoff"])!=timestamp(b["kickoff"]):
            raise ValueError("Kickoff mismatch")
        score=r["score"]
        if len(score)!=2 or any(type(x)!=int or x<0 for x in score):
            raise ValueError("Invalid score")
        p=b["probabilities"]
        result.append(dict(id=b["id"],probability=p["total_ge_3"],outcome=int(sum(score)>=3),status="FINISHED",outcome_verified=True,kickoff=b["kickoff"],prediction_at=b["prediction_at"],original_hash=entry["hash"]))
    return result
