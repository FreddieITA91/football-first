"""Probe public OpenFootball season catalog without downloading unapproved datasets."""
import json
from pathlib import Path
from ff_collect import discover,season,LEAGUES
from datetime import datetime,timezone

def run(root=Path(".")):
    current=season(datetime.now(timezone.utc))
    try:
        available=discover(current)
        result={"season":current,"available":available,"requested_missing":sorted(set(LEAGUES)-set(available)),"additional_candidates":sorted(set(available)-set(LEAGUES))}
    except (OSError,ValueError,KeyError,TypeError) as exc:
        result={"season":current,"error":str(exc),"available":[]}
    p=root/"reports"/"catalog.json"
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))
    return result

if __name__=="__main__":
    run()
