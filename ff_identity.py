"""Competition-scoped aliases; no inferred identity or automatic date shifts."""
from ff_compare import team

def resolver(entries):
    index={}
    for e in entries:
        if not all(isinstance(e.get(k),str) and e[k].strip() for k in ("competition","alias","canonical","evidence_ref")):
            raise ValueError("Incomplete alias evidence")
        key=(e["competition"],team(e["alias"]))
        value=team(e["canonical"])
        if not key[1] or not value or (key in index and index[key]!=value):
            raise ValueError("Conflicting alias")
        index[key]=value
    if any(index.get((c,v),v)!=v for (c,a),v in index.items()):
        raise ValueError("Chained aliases are not permitted")
    return lambda competition,name:index.get((competition,team(name)),team(name))
