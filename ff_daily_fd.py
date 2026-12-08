"""Opt-in Football-Data.org calendar and private shadow results adapter.

It never infers a final whistle: results carry a declared scheduled estimate.
"""
import argparse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, Request
from zoneinfo import ZoneInfo
from ff_daily import file_mode, policy, read, root_dir, stamp

HOST = "https://api.football-data.org/v4"
PROVIDER = "football-data-org"
LIMIT = 4_000_000


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def get(url, token):
    request = Request(url, headers={"X-Auth-Token": token, "Accept": "application/json",
                                    "User-Agent": "FootballFirstResearch/1.0"})
    with build_opener(NoRedirect()).open(request, timeout=20) as response:
        data = response.read(LIMIT+1)
    if len(data)>LIMIT:
        raise ValueError("Football-Data response limit")
    return data


def write(folder, name, data):
    fd, part = tempfile.mkstemp(prefix=".fd-", dir=folder)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(part,folder/name)
    finally:
        Path(part).unlink(missing_ok=True)


def decode(raw, code, day, at, zone):
    payload = json.loads(raw)
    rows = payload["matches"]
    if type(rows) is not list:
        raise ValueError("Malformed match list")
    digest = hashlib.sha256(raw).hexdigest()
    proof = dict(provider=PROVIDER, observed_at=at.isoformat(), payload_hash=digest)
    status, calendar = "COMPLETE", []
    touched, repeated = set(), set()
    for r in rows:
        try:
            if r["competition"]["code"]!=code:
                raise ValueError("Wrong competition")
            kickoff=stamp(r["utcDate"])
            local=kickoff.astimezone(zone).date()
            if local not in (day,day+timedelta(days=1)):
                continue
            # Tomorrow's fixtures are listed for early forecasts; coverage stays about today.
            today=local==day
            if r["status"] in {"SCHEDULED","SUSPENDED"}:
                if today:
                    status="PARTIAL"  # No confirmed time.
                continue
            if r["status"] not in {"TIMED","POSTPONED","CANCELLED"}:
                if today and r["status"] not in {"FINISHED","IN_PLAY","PAUSED","AWARDED"}:
                    status="PARTIAL"
                continue
            mid,h,a = r["id"],r["homeTeam"]["id"],r["awayTeam"]["id"]
            start = r["season"]["startDate"]
            year = datetime.strptime(start,"%Y-%m-%d").year
            if not all(type(v) is int and v>0 for v in (mid,h,a)) or h==a or mid in touched:
                raise ValueError("Missing or repeated identifier")
            touched.add(mid)
            calendar.append({**proof,"competition":code,"season":str(year),"match_id":f"fd-{mid}",
                             "home":f"fd-{h}","away":f"fd-{a}","kickoff":kickoff.isoformat(),
                             "status":"SCHEDULED" if r["status"]=="TIMED" else r["status"],
                             "source_ref":f"{HOST}/matches/{mid}"})
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            status="PARTIAL"
            if isinstance(r,dict) and r.get("id") in touched:
                repeated.add(f"fd-{r['id']}")
    # A match listed twice is ambiguous: drop every copy, not just the later one.
    calendar=[f for f in calendar if f["match_id"] not in repeated]
    if payload.get("resultSet",{}).get("count") != len(rows):
        status="PARTIAL"
    return calendar,{**proof,"competition":code,"day":day.isoformat(),"status":status,
                     "source_ref":f"{HOST}/competitions/{code}/matches"}


RESULT_STATE = "fd-results.json"
# Football-Data.org exposes no final whistle and lastUpdated is never used as one.
# Result timing is therefore the scheduled kickoff plus this declared estimate,
# labelled timing="scheduled_estimate" so it is never mistaken for a measurement.
ESTIMATED_DURATION = timedelta(minutes=115)


def regulation_score(score):
    duration = score.get("duration", "REGULAR")
    part = score["fullTime"] if duration == "REGULAR" else score["regularTime"]
    values = [part["home"], part["away"]]
    if not all(type(v) is int and 0 <= v <= 40 for v in values):
        raise ValueError("Missing regulation score")
    return values


def decode_results(raw, code, at):
    """Private shadow results: FINISHED matches with a regulation score only."""
    payload = json.loads(raw)
    rows = payload["matches"]
    if type(rows) is not list:
        raise ValueError("Malformed match list")
    proof = dict(provider=PROVIDER, observed_at=at.isoformat(), payload_hash=hashlib.sha256(raw).hexdigest())
    out, seen, twice = [], set(), set()
    for r in rows:
        try:
            if r["status"] != "FINISHED" or r["competition"]["code"] != code:
                continue
            kickoff = stamp(r["utcDate"])
            final = min(kickoff+ESTIMATED_DURATION, at)
            mid, h, a = r["id"], r["homeTeam"]["id"], r["awayTeam"]["id"]
            if mid in seen:
                twice.add(f"fd-{mid}")
                continue
            if final <= kickoff or not all(type(v) is int and v > 0 for v in (mid, h, a)) or h == a:
                continue
            seen.add(mid)
            year = datetime.strptime(r["season"]["startDate"], "%Y-%m-%d").year
            out.append({**proof, "competition":code, "season":str(year), "match_id":f"fd-{mid}",
                        "home":f"fd-{h}", "away":f"fd-{a}", "kickoff":kickoff.isoformat(),
                        "status":"FINISHED", "actual_kickoff":kickoff.isoformat(),
                        "final_at":final.isoformat(), "score":regulation_score(r["score"]),
                        "timing":"scheduled_estimate", "source_ref":f"{HOST}/matches/{mid}"})
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            continue
    # A result listed twice in one payload may disagree: keep neither copy.
    return [r for r in out if r["match_id"] not in twice]


def keep(store, raw):
    """Archive exact response bytes by SHA-256; refuse a changed archived copy."""
    digest = hashlib.sha256(raw).hexdigest()
    rawpath = store/(digest+".json")
    if rawpath.exists() or rawpath.is_symlink():
        file_mode(rawpath)
        with rawpath.open("rb") as source:
            if hashlib.sha256(source.read(LIMIT+1)).hexdigest() != digest:
                raise ValueError("Archived response changed")
    else:
        write(store, rawpath.name, raw)
    return digest


MAX_BACKOFF = 24 * 3600  # A hostile or broken Retry-After never silences a feed for longer.


def retry_deadline(error, now):
    value=(error.headers or {}).get("Retry-After","")
    if value.isascii() and value.isdigit() and len(value)<=9:
        return now+timedelta(seconds=min(MAX_BACKOFF,max(900,int(value))))
    try:
        return min(now+timedelta(seconds=MAX_BACKOFF),
                   max(now+timedelta(minutes=15),parsedate_to_datetime(value).astimezone(timezone.utc)))
    except (ValueError,TypeError,OverflowError):
        return now+timedelta(minutes=15)


def repair_results(folder, store, comps, token, clock, fetch, sleep, results):
    """At most one FINISHED-results request per competition per day.

    The first request loads the current season so venue history exists; later
    ones cover the last few days to repair missed cycles with small payloads.
    """
    path = folder/RESULT_STATE
    try:
        state = read(path, 100000) if path.exists() or path.is_symlink() else {}
        done = state.get("repaired", {})
        if not isinstance(done, dict) or not all(isinstance(v, str) for v in done.values()):
            raise ValueError("Invalid result repair state")
        for v in done.values():
            stamp(v)
    except (OSError, ValueError, TypeError, AttributeError):
        # Corrupt bookkeeping only costs a full-season reload, never the calendar.
        done = {}
    for code in comps:
        now = clock().astimezone(timezone.utc)
        last = done.get(code)
        if last is not None and now-stamp(last) < timedelta(hours=24):
            continue
        query = {"status":"FINISHED"}
        if last is not None:
            query.update(dateFrom=(stamp(last)-timedelta(days=3)).date(), dateTo=now.date())
        sleep(6.5)
        try:
            raw = fetch(f"{HOST}/competitions/{code}/matches?{urlencode(query)}", token)
            observed = clock().astimezone(timezone.utc)
            keep(store, raw)
            results.extend(decode_results(raw, code, observed))
            done[code] = observed.isoformat()
        except HTTPError as exc:
            if exc.code in (401,403,429) or 500 <= exc.code <= 599:
                deadline = retry_deadline(exc, clock().astimezone(timezone.utc))
                write(folder, "fd-backoff.json", json.dumps({"until":deadline.isoformat()}).encode())
                break
        except (OSError,ValueError,AttributeError,TypeError,KeyError):
            continue
    write(folder, RESULT_STATE, json.dumps({"repaired":done}, sort_keys=True).encode())


def collect(folder, enabled, token, clock=lambda:datetime.now(timezone.utc), fetch=get, sleep=time.sleep,
            *, external=None, publish=True, verified_private_hosted=False):
    if (os.environ.get("GITHUB_ACTIONS")=="true" and not verified_private_hosted) or not enabled or not token or len(token)>256 or any(c.isspace() for c in token):
        raise ValueError("Live calendar is off without explicit private activation and credentials")
    folder=root_dir(folder)
    config=read(folder/"source-policy.json",100000)
    rule=next((x for x in config["sources"] if x.get("provider")==PROVIDER),{})
    sources=policy(config)
    now=clock().astimezone(timezone.utc)
    if PROVIDER not in sources or "fixture" not in sources[PROVIDER][0] or rule.get("archive_raw") is not True:
        raise ValueError("No reviewed fixture and raw-archive permission")
    if sources[PROVIDER][2]>now:
        raise ValueError("Provider approval not in effect")
    comps=rule.get("competitions")
    if not isinstance(comps,list) or not 1<=len(comps)<=16 or len(set(comps))!=len(comps) or not all(
            isinstance(c,str) and 2<=len(c)<=8 and c.isascii() and c.isalnum() and c==c.upper() for c in comps):
        raise ValueError("Explicit confirmed competitions required")
    store=folder/"raw-fd"
    store.mkdir(mode=0o700,exist_ok=True)
    root_dir(store)
    supplement=folder/"supplement.json"
    ext, supplement_status = external or {}, "included" if external else "absent"
    if external is None and (supplement.exists() or supplement.is_symlink()):
        try:
            candidate=read(supplement,20*1024*1024)
            if not now-timedelta(hours=12)<=stamp(candidate["generated_at"])<=now:
                supplement_status="stale_or_future"
            elif any(not isinstance(candidate.get(key,[]),list)
                     for key in ("market","result","news","tactical","player","fixture","coverage")):
                supplement_status="invalid"
            else:
                ext,supplement_status=candidate,"included"
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            supplement_status="invalid"
    zone=ZoneInfo("Europe/Rome")
    day=now.astimezone(zone).date()
    # Rome local midnight falls on the previous UTC date; filter back to local day after fetch.
    bounds=urlencode({"dateFrom":day-timedelta(days=1),"dateTo":day+timedelta(days=1)})
    rows,covers,unavailable,results=[],[],[],[]
    with_results,limited="result" in sources[PROVIDER][0],False
    backoff=folder/"fd-backoff.json"
    wait_until=stamp(read(backoff,1000)["until"]) if backoff.exists() or backoff.is_symlink() else None
    if wait_until and now<wait_until:
        unavailable=list(comps)
    else:
        failures=0
        for i,code in enumerate(comps):
            if i:
                sleep(6.5)
            try:
                raw=fetch(f"{HOST}/competitions/{code}/matches?{bounds}",token)
                observed=clock().astimezone(timezone.utc)
                fixtures,coverage=decode(raw,code,day,observed,zone)
                keep(store,raw)
                rows.extend(fixtures)
                covers.append(coverage)
                if with_results:
                    results.extend(decode_results(raw,code,observed))
                failures=0
            except HTTPError as exc:
                unavailable.append(code)
                # 401/429 are account-wide. 403 (competition outside the plan) and a
                # single 5xx are per competition; two 5xx in a row mean the service is down.
                failures=failures+1 if 500<=exc.code<=599 else 0
                if exc.code in (401,429) or failures>=2:
                    unavailable.extend(comps[i+1:])
                    limited=True
                    deadline=retry_deadline(exc,clock().astimezone(timezone.utc))
                    write(folder,"fd-backoff.json",json.dumps({"until":deadline.isoformat()}).encode())
                    break
            except (OSError,ValueError,AttributeError,TypeError,KeyError):
                unavailable.append(code)
        if with_results and not limited:
            try:
                repair_results(folder,store,[c for c in comps if c not in unavailable],token,clock,fetch,sleep,results)
            except (OSError,ValueError,AttributeError,TypeError,KeyError):
                pass  # Results repair is best effort; the calendar already collected is kept.
    merged={key:ext.get(key,[]) for key in ("market","news","tactical","player")}
    merged["result"]=ext.get("result",[])+results
    merged.update(generated_at=clock().astimezone(timezone.utc).isoformat(),
                  intake={"football_data_unavailable":unavailable,"supplement":supplement_status},
                  fixture=ext.get("fixture",[])+rows,coverage=ext.get("coverage",[])+covers)
    if publish:
        write(folder,"snapshot.json",json.dumps(merged,allow_nan=False).encode())
    result = {"calendar_matches":len(rows),"unavailable":unavailable,"supplement":supplement_status,"eligible_for_science":False}
    if not publish:
        result["snapshot"] = merged
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state",required=True)
    p.add_argument("--enable-reviewed-api",action="store_true")
    args=p.parse_args()
    os.umask(0o077)
    print(json.dumps(collect(args.state,args.enable_reviewed_api,os.environ.get("FF_FD_TOKEN"))))


if __name__=="__main__":
    main()
