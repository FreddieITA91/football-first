import json
from pathlib import Path
from collections import defaultdict
import unicodedata
from datetime import date

def team(s):
    return "".join(c for c in unicodedata.normalize("NFKD",s.casefold()) if c.isalnum())

def compare(primary,secondary,aliases=None):
    from ff_identity import resolver
    resolve=resolver(aliases or [])
    index=defaultdict(list)
    for r in secondary:
        index[(r["competition"],r["date"],resolve(r["competition"],r["home"]),resolve(r["competition"],r["away"]))].append(r)
    shared={r['competition'] for r in secondary}
    team_pairs=defaultdict(list)
    for r in secondary:
        team_pairs[(r['competition'],resolve(r['competition'],r['home']),resolve(r['competition'],r['away']))].append(r)
    reasons=defaultdict(int)
    offsets=defaultdict(int)
    unresolved=defaultdict(set)
    counts=dict(matched=0,score_agreement=0,score_conflict=0,ambiguous=0,unmatched=0,missing_score=0,official_verified=0)
    for r in primary:
        if r["competition"] not in shared:
            continue
        candidates=index.get((r["competition"],r["date"],resolve(r["competition"],r["home"]),resolve(r["competition"],r["away"])),[])
        if len(candidates)!=1:
            counts["ambiguous" if candidates else "unmatched"]+=1
            if not candidates:
                pair=team_pairs.get((r["competition"],resolve(r["competition"],r["home"]),resolve(r["competition"],r["away"])),[])
                reasons["date_mismatch" if pair else "team_identity_unresolved"]+=1
                if pair:
                    delta=min((date.fromisoformat(x["date"])-date.fromisoformat(r["date"])).days for x in pair) if len(pair)==1 else None
                    offsets[str(delta) if delta is not None else "multiple_candidates"]+=1
                else:
                    unresolved[r["competition"]].update((r["home"],r["away"]))
            continue
        counts["matched"]+=1
        other=candidates[0]
        if r.get("score") is None or other.get("score") is None:
            counts["missing_score"]+=1
        else:
            counts["score_agreement" if r["score"]==other["score"] else "score_conflict"]+=1
    counts['unmatched_reasons']=dict(reasons)
    counts['date_offsets_days']=dict(offsets)
    counts['unresolved_team_names']={k:sorted(v) for k,v in unresolved.items()}
    return counts

def run(root=Path(".")):
    p=root/"reports"
    primary=json.loads((p/"normalized_unverified.json").read_text())["matches"]
    secondary=json.loads((root/".ff_transient"/"secondary.json").read_text())
    alias_path=root/'data'/'team_aliases.json'
    result=compare(primary,secondary,json.loads(alias_path.read_text()) if alias_path.exists() else [])
    (p/"comparison.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))

if __name__=="__main__":
    run()
