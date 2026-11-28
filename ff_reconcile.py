"""Reconcile explicitly mapped sources; never infer independence from URLs."""
from ff_data import timestamp

def reconcile(left,right,approved_pairs):
    pairs=set(tuple(sorted(p)) for p in approved_pairs)
    index={}
    for row in right:
        key=(row["competition"],row["date"],row["home"],row["away"])
        index.setdefault(key,[]).append(row)
    verified=[]
    conflicts=0
    unmatched=0
    for row in left:
        key=(row["competition"],row["date"],row["home"],row["away"])
        candidates=[r for r in index.get(key,[]) if r.get("provider") and row.get("provider") and r["provider"]!=row["provider"] and tuple(sorted((r["provider"],row["provider"]))) in pairs]
        if not candidates or row.get("score") is None:
            unmatched+=1
            continue
        if any(r.get("score")!=row["score"] for r in candidates):
            conflicts+=1
            continue
        if not row.get("kickoff") or any(r.get("kickoff")!=row["kickoff"] for r in candidates):
            unmatched+=1
            continue
        if any(timestamp(r["observed_at"])<=timestamp(row["kickoff"]) for r in [row]+candidates):
            unmatched+=1
            continue
        verified.append(dict(row,outcome_verified=True,status="FINISHED",verification_sources=sorted({r["source"] for r in [row]+candidates})))
    return dict(matches=verified,conflicts=conflicts,unmatched=unmatched)
