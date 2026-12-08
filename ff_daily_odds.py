"""Private The Odds API h2h snapshots, with strict fixture identity and budget."""
from datetime import timedelta
import hashlib
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, Request
from zoneinfo import ZoneInfo
from ff_daily import bounded_number, file_mode, identifier, j, not_finite, read, root_dir, stamp
from ff_daily_fd import NoRedirect, retry_deadline, write

PROVIDER = "the-odds-api"
BASE = "https://api.the-odds-api.com/v4"
LIMIT = 4_000_000


def get(url):
    with build_opener(NoRedirect()).open(Request(url,headers={"Accept":"application/json",
                       "User-Agent":"FootballFirstResearch/1.0"}),timeout=15) as response:
        return response.read(LIMIT+1)


def decode(raw, code, sport, fixtures, aliases, observed):
    data=json.loads(raw,parse_constant=not_finite)
    if type(data) is not list:
        raise ValueError("Invalid odds payload")
    digest=hashlib.sha256(raw).hexdigest()
    matches, seen, ambiguous = {}, {}, set()
    for fixture in fixtures:
        if fixture["competition"]!=code:
            continue
        key=(fixture["home"],fixture["away"],stamp(fixture["kickoff"]))
        if key in matches and matches[key]!=fixture["match_id"]:
            ambiguous.add(key)
        matches[key]=fixture["match_id"]
    for event in data:
        try:
            k=stamp(event["commence_time"])
            if event["sport_key"]!=sport or observed>=k:
                continue
            h,a=event["home_team"],event["away_team"]
            key=(aliases[h],aliases[a],k)
            if key not in matches or key in ambiguous:
                continue
            eid=identifier(event["id"])
            if key in seen and seen[key][0]!=event:
                ambiguous.add(key)
            seen[key]=(event,eid)
        except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
            continue
    rows=[]
    for key,(event,eid) in seen.items():
        if key in ambiguous:
            continue
        books={}
        for book in event.get("bookmakers",[]):
            try:
                bookmaker=identifier(book["key"])
                hs=[m for m in book["markets"] if m["key"]=="h2h"]
                if len(hs)!=1:
                    continue
                m=hs[0]
                upstream=stamp(m.get("last_update") or book["last_update"])
                if not observed-timedelta(hours=6)<=upstream<=observed:
                    continue
                outcomes=m["outcomes"]
                prices={r["name"]:r["price"] for r in outcomes}
                expected=(event["home_team"],"Draw",event["away_team"])
                if len(outcomes)!=3 or len(prices)!=3 or set(prices)!=set(expected):
                    continue
                odds=[prices[k] for k in expected]
                if not all(bounded_number(p,1.01,1000) for p in odds):
                    continue
                row={"provider":PROVIDER,"match_id":matches[key],"kickoff":key[2].isoformat(),"observed_at":observed.isoformat(),
                     "upstream_updated_at":upstream.isoformat(),"payload_hash":digest,
                     "source_ref":f"{BASE}/sports/{sport}/events/{eid}/odds",
                     "bookmaker":bookmaker,"market":"1X2_FT","decimal":odds}
                books[bookmaker]=row if bookmaker not in books else None
            except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
                continue
        rows.extend(r for r in books.values() if r is not None)
    return rows,digest


def validate(config):
    budget=config["monthly_request_cap"]
    league_map=config["sports"]
    aliases=config["team_aliases"]
    region=config["region"]
    if (type(budget) is not int or not 1<=budget<=450 or type(league_map) is not dict or not 1<=len(league_map)<=40
            or region not in {"eu","uk","us","us2","au"} or type(aliases) is not dict
            or len(aliases)>10000 or len(set(league_map.values()))!=len(league_map)):
        raise ValueError("Invalid bounded odds configuration")
    for code,sport in league_map.items():
        identifier(code)
        if not isinstance(sport,str) or not re.fullmatch(r"soccer_[a-z0-9_]{2,60}",sport):
            raise ValueError("Invalid sport key")
        if type(aliases.get(code)) is not dict or len(aliases[code])>1000:
            raise ValueError("Missing reviewed aliases")
        for value in aliases[code].values():
            identifier(value)
        if len(set(aliases[code].values())) != len(aliases[code]):
            raise ValueError("Two names map to one team")
    return budget, league_map, aliases, region


def collect(folder, config, fixtures, token, clock, fetch=get):
    budget,sports,aliases,region=validate(config)
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}",token):
        raise ValueError("Market credentials missing")
    now=clock()
    zone=ZoneInfo("Europe/Rome")
    day=now.astimezone(zone).date()
    month=now.strftime("%Y-%m")
    path=folder/"odds-budget.json"
    meter=read(path,100000) if path.exists() or path.is_symlink() else {}
    if meter and month < meter["month"]:
        raise ValueError("Clock rollback in odds metering")
    block=meter.get("backoff_until")
    if meter.get("month")!=month:
        meter={"month":month,"reserved":0,"slots":{}}
    if block and stamp(block)>now:
        return [],{"status":"backoff","reserved":meter["reserved"],"cap":budget}
    output, failures, tried = [], [], []
    raw_dir=folder/"raw-odds"
    raw_dir.mkdir(mode=0o700,exist_ok=True)
    root_dir(raw_dir)
    def save():
        write(folder,path.name,j(meter).encode())
    for code,sport in sports.items():
        if len(tried)>=4:  # Bound systemd run time across slow providers.
            break
        now=clock()
        eligible=[f for f in fixtures if f["competition"]==code and f["status"]=="SCHEDULED"
                  and stamp(f["kickoff"]).astimezone(zone).date()==day
                  and now<stamp(f["kickoff"])<=now+timedelta(hours=16)]
        if not eligible:
            continue
        first=min(stamp(f["kickoff"]) for f in eligible)
        slot=f"{day}/{code}/"+("early" if first-now>timedelta(hours=5) else "prematch")
        if slot in meter["slots"]:
            continue
        last=max((stamp(value) for key,value in meter["slots"].items() if key.startswith(f"{day}/{code}/")),default=None)
        if last and now-last<timedelta(minutes=30):
            continue
        if meter["reserved"]>=budget:
            return output,{"status":"quota_reached","reserved":meter["reserved"],"cap":budget,"queried":tried}
        meter["reserved"]+=1
        meter["slots"][slot]=now.isoformat()
        save()  # Reserve conservatively before any network call, even on failure.
        tried.append(code)
        url=f"{BASE}/sports/{sport}/odds?"+urlencode({"apiKey":token,"regions":region,"markets":"h2h","oddsFormat":"decimal"})
        try:
            raw=fetch(url)
            observed=clock()
            if len(raw)>LIMIT:
                raise ValueError("Odds response too large")
            parsed,digest=decode(raw,code,sport,eligible,aliases[code],observed)
            target=raw_dir/(digest+".json")
            if target.exists() or target.is_symlink():
                file_mode(target)
                with target.open("rb") as stream:
                    if hashlib.sha256(stream.read(LIMIT+1)).hexdigest()!=digest:
                        raise ValueError("Archived odds changed")
            else:
                write(raw_dir,target.name,raw)
            output.extend(parsed)
        except HTTPError as exc:
            failures.append(code)
            if exc.code in (401,403,429) or 500<=exc.code<=599:
                meter["backoff_until"]=retry_deadline(exc,clock()).isoformat()
                save()
                break
        except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError):
            failures.append(code)
    return output,{"status":"partial" if failures else "ok","reserved":meter["reserved"],
                   "cap":budget,"queried":tried,"failed_competitions":failures,"quotes":len(output)}
