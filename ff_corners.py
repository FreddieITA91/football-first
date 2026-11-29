"""Exploratory completed-match corner statistics; never feeds FF-P0."""
from statistics import mean

def summarize(rows):
    seen=set()
    groups={}
    for row in rows:
        if row.get("status")!="FINISHED" or row.get("outcome_verified") is not True:
            continue
        if row["id"] in seen:
            raise ValueError("Duplicate corner observation")
        seen.add(row["id"])
        g=groups.setdefault(row["competition"],{"eligible":0,"total":[],"first_half":[],"second_half":[],"inconsistent":0})
        g["eligible"]+=1
        if not row.get("corner_source"):
            continue
        values=[row.get(k) for k in ("corners_total","corners_first_half","corners_second_half")]
        if any(v is not None and (type(v)!=int or v<0) for v in values):
            g["inconsistent"]+=1
            continue
        if all(v is not None for v in values) and values[0]!=sum(values[1:]):
            g["inconsistent"]+=1
            continue
        for k,v in zip(("total","first_half","second_half"),values):
            if v is not None:
                g[k].append(v)
    result={}
    for league,g in groups.items():
        result[league]={"eligible":g["eligible"],"inconsistent":g["inconsistent"]}
        for k in ("total","first_half","second_half"):
            a=g[k]
            result[league][k]={"n":len(a),"mean":mean(a) if a else None,
                "frequency_at_least":{str(t):sum(v>=t for v in a)/len(a) for t in range(1,max(a)+1)} if a else {}}
    return {"scope":"exploratory_completed_only","competitions":result}
