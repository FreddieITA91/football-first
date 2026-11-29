"""Retrospective aggregate benchmark only; no live signals or wagering outputs."""
import math
from statistics import mean
from ff_data import timestamp
from ff_metrics import evaluate

def normalize(prices):
    if len(prices)<2 or any(not math.isfinite(x) or x<=1 for x in prices):
        raise ValueError("Invalid decimal prices")
    inverse=[1/x for x in prices]
    total=sum(inverse)
    return [x/total for x in inverse]

def benchmark(records):
    """Compare frozen model and external consensus on identical completed cases.
    Input snapshots must be licensed and independently timestamped.
    No individual match probabilities are returned.
    """
    model, market, changes = [], [], []
    eligible=0
    conflicts=0
    for r in records:
        if r.get("status")!="FINISHED" or not r.get("outcome_verified"):
            continue
        eligible+=1
        kickoff=timestamp(r["kickoff"])
        cutoff=timestamp(r["prediction_at"])
        if cutoff>=kickoff:
            raise ValueError("Non-prospective model")
        by_provider={}
        for s in r.get("snapshots",[]):
            t=timestamp(s["observed_at"])
            if t>=kickoff or not s.get("provider") or not s.get("source"):
                continue
            if len(s["prices"])!=2:
                raise ValueError("Expected ordered total >=3 / total <3")
            by_provider.setdefault(s["provider"],[]).append((t,normalize(s["prices"])[0]))
        matched=[]
        for seq in by_provider.values():
            by_time={}
            for t,p in seq:
                by_time.setdefault(t,set()).add(p)
            if any(len(v)>1 for v in by_time.values()):
                conflicts+=1
                continue
            seq=sorted((t,next(iter(v))) for t,v in by_time.items())
            before=[p for t,p in seq if t<=cutoff]
            if before:
                matched.append(before[-1])
                changes.append(seq[-1][1]-before[0])
        if not matched:
            continue
        base=dict(id=r["id"],outcome=r["outcome"])
        model.append(dict(base,probability=r["probability"]))
        market.append(dict(base,probability=mean(matched)))
    if not model:
        return {"n":0,"status":"insufficient_verified_data","eligible":eligible,"conflicting_provider_series":conflicts}
    return {"n":len(model),"eligible":eligible,"conflicting_provider_series":conflicts,"coverage":len(model)/eligible,"model":evaluate(model),"market":evaluate(market),
            "mean_absolute_movement":mean(abs(x) for x in changes)}
