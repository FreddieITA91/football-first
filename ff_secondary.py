"""Candidate source; independence and redistribution approval remain explicit gates."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from ff_openligadb import BASE, lock_cache, update

def collect(root=Path("."), *, cache=None, contact=None, matchday=None):
    if any(x is not None for x in (cache, contact, matchday)) and (
            cache is None or contact is None or type(matchday) is not int or not 1 <= matchday <= 34):
        raise ValueError("Private cache, contact and Bundesliga matchday (1–34) are required")
    if cache is not None and os.environ.get("GITHUB_ACTIONS") == "true":
        raise ValueError("Hosted OpenLigaDB polling disabled")
    now=datetime.now(timezone.utc)
    year=now.year if now.month>=7 else now.year-1
    results=[]
    normalized=[]
    for code,league in (("de.1","bl1"),("de.2","bl2"),("de.3","bl3")):
        url=f"{BASE}/getmatchdata/{league}/{year}"
        if cache is None or league != "bl1":
            results.append(dict(code=code, source=url, provider="openligadb",
                                status="disabled_no_private_cache" if cache is None else "outside_pilot",
                                verified=False))
            continue
        url += f"/{matchday}"
        try:
            with lock_cache(cache, root) as folder:
                rows, observed, status = update(folder, year, matchday, contact)
            when = (datetime.fromtimestamp(observed, timezone.utc).isoformat()
                    if observed is not None else None)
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
                    normalized.append(dict(competition=code,date=kickoff.date().isoformat(),home=row["team1"]["teamName"],away=row["team2"]["teamName"],kickoff=kickoff.isoformat(),score=[scores[0]["pointsTeam1"],scores[0]["pointsTeam2"]] if row.get("matchIsFinished") is True else None,provider="openligadb",source=url,observed_at=when))
                    valid+=1
                except (KeyError,ValueError,TypeError,AttributeError):
                    rejected+=1
            results.append(dict(code=code,source=url,provider="openligadb",count=len(rows),valid=valid,finished=finished,rejected=rejected,observed_at=when,status=status,verified=False))
        except (OSError,ValueError,TypeError) as exc:
            results.append(dict(code=code,source=url,status="cache_unavailable",error_type=type(exc).__name__,verified=False))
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
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-cache", type=Path)
    parser.add_argument("--matchday", type=int)
    args=parser.parse_args()
    collect(cache=args.private_cache, matchday=args.matchday,
            contact=os.environ.get("FF_OPENLIGADB_CONTACT") if args.private_cache else None)
