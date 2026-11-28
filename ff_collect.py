"""Collect public-domain match data; single-source records remain unverified."""
import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen, Request
import re
from concurrent.futures import ThreadPoolExecutor

BASE="https://raw.githubusercontent.com/openfootball/football.json/master/"
LEAGUES=("en.1","en.2","en.3","en.4","de.1","de.2","de.3","it.1","it.2","es.1","es.2","fr.1","fr.2")
def season(now):
    year=now.year if now.month>=7 else now.year-1
    return f"{year}-{(year+1)%100:02d}"

def discover(current):
    url="https://api.github.com/repos/openfootball/football.json/contents/"+current
    with urlopen(Request(url,headers={"Accept":"application/vnd.github+json","User-Agent":"FootballFirstResearch"}),timeout=12) as response:
        rows=json.loads(response.read(2_000_000))
    return sorted({row["name"][:-5] for row in rows if row.get("type")=="file" and re.fullmatch(r"[a-z]{2}\.\d+\.json",row.get("name",""))})

def collect(root=Path(".")):
    current=season(datetime.now(timezone.utc))
    discovery_error=None
    try:
        available=discover(current)
        codes=sorted(set(LEAGUES)&set(available))
    except (OSError,ValueError,KeyError,TypeError) as exc:
        discovery_error=str(exc)
        codes=list(LEAGUES)
    def fetch(code):
        url=BASE+current+"/"+code+".json"
        try:
            with urlopen(url,timeout=12) as response:
                raw=response.read(4_000_001)
            if len(raw)>4_000_000:
                raise ValueError("Oversized payload")
            data=json.loads(raw)
            if not isinstance(data["matches"],list):
                raise ValueError("Invalid schema")
            return dict(code=code,source=url,observed_at=datetime.now(timezone.utc).isoformat(),
                        sha256=hashlib.sha256(raw).hexdigest(),matches=data["matches"],
                        verified=False)
        except (OSError,ValueError,KeyError) as exc:
            return dict(code=code,source=url,error=str(exc),verified=False)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(fetch,codes))
    raw_out=root/"reports"/"unverified_source_snapshot.json"
    raw_out.parent.mkdir(parents=True,exist_ok=True)
    raw_out.write_text(json.dumps(results,indent=2,allow_nan=False)+"\\n".replace("\\n","\n"))
    out=root/"reports"/"source_coverage.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    summary={"sources":[{k:v for k,v in row.items() if k!="matches"} | {"match_count":len(row.get("matches",[]))} for row in results],
             "successful":sum("matches" in row for row in results),"attempted":len(results),"requested":len(LEAGUES),"unavailable":sorted(set(LEAGUES)-set(codes)),"discovery_error":discovery_error}
    out.write_text(json.dumps(summary,indent=2)+"\n")
    return summary
if __name__=="__main__":
    print(json.dumps(collect(),indent=2))
