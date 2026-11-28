import math
from statistics import mean

def evaluate(records):
    if not records:
        raise ValueError("Empty sample")
    if len({r["id"] for r in records}) != len(records):
        raise ValueError("Duplicate observation")
    pairs=[(r["probability"],r["outcome"]) for r in records]
    if any(not 0<=p<=1 or y not in (0,1) for p,y in pairs):
        raise ValueError("Invalid observation")
    def loss(p,y):
        p=min(1-1e-15,max(1e-15,p))
        return -y*math.log(p)-(1-y)*math.log1p(-p)
    bins=[]
    for i in range(10):
        b=[(p,y) for p,y in pairs if min(9,int(p*10))==i]
        if b:
            bins.append(dict(bin=i,count=len(b),predicted=mean(p for p,y in b),observed=mean(y for p,y in b)))
    return dict(n=len(pairs),brier=mean((p-y)**2 for p,y in pairs),
                log_loss=mean(loss(p,y) for p,y in pairs),
                baseline_brier=.25,baseline_log_loss=math.log(2),reliability=bins)
