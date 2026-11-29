import json
from pathlib import Path
from collections import defaultdict
import unicodedata

def team(s):
    return "".join(c for c in unicodedata.normalize("NFKD",s.casefold()) if c.isalnum())

def compare(primary,secondary):
    index=defaultdict(list)
    for r in secondary:
        index[(r["competition"],r["date"],team(r["home"]),team(r["away"]))].append(r)
    shared={r['competition'] for r in secondary}
    team_pairs=defaultdict(list)
    for r in secondary:
        team_pairs[(r['competition'],team(r['home']),team(r['away']))].append(r)
    reasons=defaultdict(int)
    counts=dict(matched=0,score_agreement=0,score_conflict=0,ambiguous=0,unmatched=0,missing_score=0,official_verified=0)
    for r in primary:
        if r["competition"] not in shared:
            continue
        candidates=index.get((r["competition"],r["date"],team(r["home"]),team(r["away"])),[])
        if len(candidates)!=1:
            counts["ambiguous" if candidates else "unmatched"]+=1
            if not candidates:
                pair=team_pairs.get((r["competition"],team(r["home"]),team(r["away"])),[])
                reasons["date_mismatch" if pair else "team_identity_unresolved"]+=1
            continue
        counts["matched"]+=1
        other=candidates[0]
        if r.get("score") is None or other.get("score") is None:
            counts["missing_score"]+=1
        else:
            counts["score_agreement" if r["score"]==other["score"] else "score_conflict"]+=1
    counts['unmatched_reasons']=dict(reasons)
    return counts

def run(root=Path(".")):
    p=root/"reports"
    primary=json.loads((p/"normalized_unverified.json").read_text())["matches"]
    secondary=json.loads((root/".ff_transient"/"secondary.json").read_text())
    result=compare(primary,secondary)
    (p/"comparison.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))

if __name__=="__main__":
    run()
