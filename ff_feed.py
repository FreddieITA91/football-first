import json
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter
from ff_data import timestamp
from ff_registry import digest

def prepare(rows,now):
    fixtures=[]
    history=[]
    rejected=Counter()
    ids=Counter()
    for row in rows:
        try:
            kickoff=timestamp(row["kickoff"])
            observed=timestamp(row["observed_at"])
            if observed>now or not all(isinstance(row[k],str) and row[k].strip() for k in ("competition","home","away","provider","source")) or row["home"]==row["away"]:
                raise ValueError("invalid identity or observation")
            season=kickoff.year if kickoff.month>=7 else kickoff.year-1
            identity=digest([row["competition"],season,row["home"],row["away"]])
            item=dict(row,id=identity,season=str(season))
            score=row.get("score")
            if score is not None:
                if not isinstance(score,list) or len(score)!=2 or any(type(x)!=int or x<0 for x in score) or not kickoff<observed:
                    raise ValueError("invalid historical score")
                item.update(status="FINISHED",home_goals=score[0],away_goals=score[1])
                history.append(item)
            elif kickoff>now:
                item.update(status="SCHEDULED")
                fixtures.append(item)
            else:
                rejected["past_without_final_score"]+=1
                continue
            ids[identity]+=1
        except (KeyError,ValueError,TypeError,AttributeError):
            rejected["invalid_row"]+=1
    rejected["duplicate_identity"]=sum(n for n in ids.values() if n>1)
    return [r for r in fixtures if ids[r["id"]]==1],[r for r in history if ids[r["id"]]==1],dict(rejected)

def run(root=Path(".")):
    from ff_data import features
    rows=json.loads((root/".ff_transient"/"secondary.json").read_text())
    now=datetime.now(timezone.utc)
    fixtures,history,rejected=prepare(rows,now)
    eligible=0
    for m in fixtures:
        try:
            features(m,history,now.isoformat())
            eligible+=1
        except ValueError:
            pass
    report=dict(candidate_fixtures=len(fixtures),candidate_history=len(history),feature_ready=eligible,rejections=rejected,approved=False)
    (root/"reports"/"feed.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report))
    return report

if __name__=="__main__":
    run()
