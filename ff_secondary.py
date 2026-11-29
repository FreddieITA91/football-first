"""Candidate source; independence and redistribution approval remain explicit gates."""
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen, Request

def collect(root=Path(".")):
    now=datetime.now(timezone.utc)
    year=now.year if now.month>=7 else now.year-1
    results=[]
    normalized=[]
    for code,league in (("de.1","bl1"),("de.2","bl2"),("de.3","bl3")):
        url=f"https://api.openligadb.de/getmatchdata/{league}/{year}"
        try:
            with urlopen(Request(url,headers={"User-Agent":"FootballFirstResearch"}),timeout=15) as response:
                raw=response.read(4_000_001)
            if len(raw)>4_000_000:
                raise ValueError("Oversized response")
            rows=json.loads(raw)
            if not isinstance(rows,list):
                raise ValueError("Invalid schema")
            valid=0
            finished=0
            rejected=0
            for row in rows:
                try:
                    kickoff=datetime.fromisoformat(row["matchDateTimeUTC"].replace("Z","+00:00"))
                    if kickoff.utcoffset() is None or not row["team1"]["teamName"] or not row["team2"]["teamName"]:
                        raise ValueError("Missing fixture fields")
                    if row.get("matchIsFinished") is True:
                        scores=[s for s in row["matchResults"] if s.get("resultTypeID")==2]
                        if len(scores)!=1 or any(type(scores[0].get(k))!=int or scores[0][k]<0 for k in ("pointsTeam1","pointsTeam2")):
                            raise ValueError("Missing final score")
                        finished+=1
                    normalized.append(dict(competition=code,date=kickoff.date().isoformat(),home=row["team1"]["teamName"],away=row["team2"]["teamName"],kickoff=kickoff.isoformat(),score=[scores[0]["pointsTeam1"],scores[0]["pointsTeam2"]] if row.get("matchIsFinished") is True else None,provider="openligadb",source=url,observed_at=datetime.now(timezone.utc).isoformat()))
                    valid+=1
                except (KeyError,ValueError,TypeError,AttributeError):
                    rejected+=1
            results.append(dict(code=code,source=url,provider="openligadb",count=len(rows),valid=valid,finished=finished,rejected=rejected,observed_at=datetime.now(timezone.utc).isoformat(),verified=False))
        except (OSError,ValueError,TypeError) as exc:
            results.append(dict(code=code,source=url,error=str(exc),verified=False))
    for result in results:
        result["attribution"]="Data from OpenLigaDB (www.openligadb.de), licensed under ODbL 1.0"
        result["license_ref"]="https://www.openligadb.de/en/license"
    out=root/"reports"/"secondary_coverage.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(results,indent=2)+"\n")
    transient=root/".ff_transient"
    transient.mkdir(exist_ok=True)
    (transient/"secondary.json").write_text(json.dumps(normalized))
    print(json.dumps(results))
    return results

if __name__=="__main__":
    collect()
