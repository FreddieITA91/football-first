"""Candidate source; independence and redistribution approval remain explicit gates."""
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen, Request

def collect(root=Path(".")):
    now=datetime.now(timezone.utc)
    year=now.year if now.month>=7 else now.year-1
    results=[]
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
            results.append(dict(code=code,source=url,provider="openligadb",count=len(rows),observed_at=datetime.now(timezone.utc).isoformat(),verified=False))
        except (OSError,ValueError,TypeError) as exc:
            results.append(dict(code=code,source=url,error=str(exc),verified=False))
    out=root/"reports"/"secondary_coverage.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(results,indent=2)+"\n")
    print(json.dumps(results))
    return results

if __name__=="__main__":
    collect()
