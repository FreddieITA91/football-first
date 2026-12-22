"""Private single-writer FootballFirst cycle: collect, forecast, score, report."""
import argparse
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
from collections import defaultdict
import os
import re
import sqlite3
import stat
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import build_opener, Request

import ff_daily
import ff_daily_fd as fd
import ff_daily_odds as odds
import ff_daily_fdcouk as fdcouk
import ff_daily_apifootball as apif
import ff_daily_bsd as bsd
import ff_daily_tsdb as tsdb
import ff_daily_schedule as schedule
import ff_daily_select as select
import ff_daily_autocal as autocal
import ff_daily_giocata as giocata

LIMIT = 12 * 1024 * 1024
KINDS = ("coverage", "fixture", "result", "tactical", "market", "news", "player")


def utc():
    return datetime.now(timezone.utc)


def json_write(folder, name, value):
    fd.write(folder, name, (ff_daily.j(value) + "\n").encode())


def fetch(url, token):
    headers = {"Accept":"application/json","User-Agent":"FootballFirstResearch/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    with build_opener(fd.NoRedirect()).open(Request(url, headers=headers), timeout=15) as response:
        return response.read(LIMIT + 1)


def reviewed(config, folder, now):
    if (config.get("mode") != "private_autonomous_shadow"
            or type(config.get("use_football_data", False)) is not bool):
        raise ValueError("Explicit private autonomous mode required")
    rules = ff_daily.read(folder/"source-policy.json", 100000)
    sources = ff_daily.policy(rules)
    raw_ok = {r["provider"] for r in rules["sources"] if r.get("archive_raw") is True}
    endpoints = config.get("feeds", [])
    if type(endpoints) is not list or len(endpoints) > 10:
        raise ValueError("Configure up to ten reviewed feeds")
    seen, seen_urls, validated = set(), set(), []
    native = config.get("use_football_data", False)
    market = config.get("odds")
    if market is not None:
        if (odds.PROVIDER not in raw_ok or "market" not in sources[odds.PROVIDER][0]
                or sources[odds.PROVIDER][2]>now):
            raise ValueError("No reviewed market and raw-archive permission")
        odds.validate(market)
    csv_market = config.get("fdcouk_odds")
    if csv_market is not None:
        if (fdcouk.PROVIDER not in raw_ok or "market" not in sources[fdcouk.PROVIDER][0]
                or sources[fdcouk.PROVIDER][2]>now):
            raise ValueError("No reviewed market and raw-archive permission")
        fdcouk.validate(csv_market)
        if type(csv_market.get("results", False)) is not bool or csv_market.get("results") and not {
                "result", "tactical"} <= sources[fdcouk.PROVIDER][0]:
            raise ValueError("Season results need reviewed result and tactical use")
    lineup_feeds = {}
    for key, module in (("api_football", apif), ("bsd", bsd)):
        feed = config.get(key)
        if feed is None:
            continue
        if (module.PROVIDER not in raw_ok or "news" not in sources[module.PROVIDER][0]
                or sources[module.PROVIDER][2]>now):
            raise ValueError("No reviewed news and raw-archive permission")
        if module.validate(feed)[-1] and "market" not in sources[module.PROVIDER][0]:
            raise ValueError("Lineup-feed odds need reviewed market use")
        if feed.get("cups") and not {"fixture", "result"} <= sources[module.PROVIDER][0]:
            raise ValueError("Cup calendar from a lineup feed needs reviewed fixture and result use")
        lineup_feeds[module.PROVIDER] = feed
    if config.get("thesportsdb") is not None:
        if (tsdb.PROVIDER not in raw_ok or not {"fixture", "result"} <= sources[tsdb.PROVIDER][0]
                or sources[tsdb.PROVIDER][2] > now):
            raise ValueError("No reviewed calendar, result and raw-archive permission")
        tsdb.validate(config["thesportsdb"])
        lineup_feeds[tsdb.PROVIDER] = config["thesportsdb"]
    optional = config.get("optional_feed_roles", [])
    if type(optional) is not list or not set(optional) <= {"news", "player"}:
        raise ValueError("Only news and player may be declared optional")
    for endpoint in endpoints:
        name = ff_daily.identifier(endpoint["provider"])
        url = endpoint["url"]
        u = urlsplit(url)
        token_env = endpoint.get("token_env")
        if (name in seen or url in seen_urls or name not in raw_ok or sources[name][2] > now
                or native and name == fd.PROVIDER or market is not None and name == odds.PROVIDER
                or csv_market is not None and name == fdcouk.PROVIDER
                or name in lineup_feeds
                or u.scheme != "https" or not u.hostname or u.username is not None
                or u.query or u.fragment or any(x.isspace() or ord(x)<32 for x in url)
                or (token_env is not None and (not isinstance(token_env, str)
                    or not re.fullmatch(r"FF_FEED_[A-Z0-9_]{1,60}", token_env)))):
            raise ValueError("Unreviewed or invalid autonomous feed configuration")
        seen.add(name)
        seen_urls.add(url)
        validated.append((name,url,token_env))
    if native:
        if fd.PROVIDER not in raw_ok or "fixture" not in sources[fd.PROVIDER][0] or sources[fd.PROVIDER][2]>now:
            raise ValueError("Native calendar not reviewed")
        seen.add(fd.PROVIDER)
    if not any("fixture" in sources[p][0] for p in seen):
        raise ValueError("At least one reviewed calendar feed required")
    if market is not None:
        seen.add(odds.PROVIDER)
    if csv_market is not None:
        seen.add(fdcouk.PROVIDER)
    seen.update(lineup_feeds)
    return validated, sources, seen


def archive(folder, raw):
    digest = hashlib.sha256(raw).hexdigest()
    path = folder / (digest + ".json")
    if path.exists() or path.is_symlink():
        ff_daily.file_mode(path)
        with path.open("rb") as stream:
            if hashlib.sha256(stream.read(LIMIT + 1)).hexdigest() != digest:
                raise ValueError("Private raw feed archive changed")
    else:
        fd.write(folder, path.name, raw)
    return digest


def decode(raw, name, sources, now):
    if len(raw) > LIMIT:
        raise ValueError("Autonomous feed response too large")
    doc = json.loads(raw, parse_constant=ff_daily.not_finite)
    g = ff_daily.stamp(doc["generated_at"])
    if not now-timedelta(hours=2) <= g <= now:
        raise ValueError("Stale or future normalized feed")
    clean, rejected = ff_daily.snapshot(doc, sources, now)
    if any(row["provider"] != name for kind in KINDS for row in clean[kind]):
        raise ValueError("Feed may not assert another provider identity")
    return clean, rejected, g


def recent_results(folder, now, provider, days=14, confirmed_by=None):
    """Results already stored from one provider, for cross-matching a second origin.

    Matches already confirmed by `confirmed_by` are left out, so a second origin
    is not re-sent every day. A match confirmed with statistics lacking cards or fouls is
    read once more to backfill them."""
    path = folder/"shadow.sqlite3"
    if not path.exists():
        return []
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1)
    try:
        bodies = db.execute("SELECT body FROM evidence WHERE kind='result' AND provider=?", (provider,)).fetchall()
        done = set()
        if confirmed_by:
            done = {i for (i,) in db.execute("SELECT DISTINCT id FROM evidence WHERE kind='result' AND provider=?",
                                             (confirmed_by,))}
            carded = defaultdict(bool)
            for i, body in db.execute("SELECT id, body FROM evidence WHERE kind='tactical' AND provider=?",
                                      (confirmed_by,)):
                metrics = json.loads(body).get("metrics", {})
                carded[i] |= "cards" in metrics and "fouls" in metrics
            # Read again once: a match whose statistics lack cards or fouls (fouls feed the cards
            # model; they were not an admitted metric until 2026-12-10). No statistics at all: done.
            done -= {i for i, has in carded.items() if not has}
    finally:
        db.close()
    out, seen = [], set()
    for (body,) in bodies:
        r = json.loads(body)
        k = ff_daily.stamp(r["kickoff"])
        if now - timedelta(days=days) <= k <= now and r["match_id"] not in seen and r["match_id"] not in done:
            seen.add(r["match_id"])
            out.append({key: r[key] for key in ("match_id", "competition", "season", "home", "away", "kickoff")})
    return out


def check_store(folder):
    path = folder/"shadow.sqlite3"
    if not (path.exists() or path.is_symlink()):
        return
    ff_daily.file_mode(path)
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1)
        try:
            verdict = db.execute("PRAGMA quick_check").fetchone()
        finally:
            db.close()
    except sqlite3.Error as exc:
        raise ValueError("Shadow store unreadable") from exc
    if verdict != ("ok",):
        raise ValueError("Shadow store failed integrity check")


def run(folder, *, clock=utc, request=fetch, fd_collect=fd.collect, verified_private_hosted=False,
        schedule_mode=None, apif_fetch=None, bsd_fetch=None, tsdb_fetch=None, sleep=None):
    """schedule_mode: None runs everything (legacy); "scheduled" follows ff_daily_schedule;
    "manual" collects everything and issues today's forecasts without revising."""
    if os.environ.get("GITHUB_ACTIONS")=="true" and not verified_private_hosted:
        raise ValueError("Autonomous live cycle is disabled on hosted CI without verified private archive")
    folder = ff_daily.root_dir(folder)
    lockfd = os.open(folder/".autonomous.lock", os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK, 0o600)
    with os.fdopen(lockfd,"rb") as lock:
        s = os.fstat(lock.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077 or s.st_uid != os.getuid():
            raise ValueError("Unsafe autonomous lock")
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        start = clock()
        config = ff_daily.read(folder/"autonomous.json", 100000)
        endpoints, sources, configured = reviewed(config, folder, start)
        configured_targets=config.get("target_competitions",list(ff_daily.COMPETITIONS))
        if (type(configured_targets) is not list or not 1<=len(configured_targets)<=200
                or len({ff_daily.identifier(c) for c in configured_targets})!=len(configured_targets)):
            raise ValueError("Invalid competition coverage targets")
        check_store(folder)  # Before any request: a broken store would waste quota every cycle.
        label, plan = None, None
        if schedule_mode == "scheduled":
            label, plan = schedule.phase(folder, start)
            if label is None:
                # Nothing due: no request and no file written, so nothing is committed. Once after a change
                # of the bet rule the day's bet is redone from the store (no request) so it shows at once.
                if (giocata.load(folder) or {}).get("rule") != giocata.RULE:
                    try:
                        giocata.update(folder, clock())
                    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
                        pass
                return {"state":"idle","day":start.astimezone(schedule.ROME).date().isoformat(),
                        "calendar_count":0,"predictions_added":0,"scored_history":None}
        elif schedule_mode == "manual":
            label, plan = schedule.manual(start)
        elif schedule_mode is not None:
            raise ValueError("Unknown schedule mode")
        if plan is not None:
            plan["label"] = label
        raw_dir = folder/"raw-normalized"
        raw_dir.mkdir(mode=0o700, exist_ok=True)
        ff_daily.root_dir(raw_dir)
        status, rows = {}, {kind:[] for kind in KINDS}
        backoff_path=folder/"feed-backoff.json"
        backoff=ff_daily.read(backoff_path,30000) if backoff_path.exists() or backoff_path.is_symlink() else {}
        for name, url, token_env in endpoints:
            if name in backoff and ff_daily.stamp(backoff[name])>clock():
                status[name]={"status":"backoff"}
                continue
            token = os.environ.get(token_env) if token_env else None
            if token_env and (not token or len(token)>4096 or not re.fullmatch(r"[!-~]+", token)):
                status[name]={"status":"credential_missing"}
                continue
            try:
                raw = request(url, token)
                received = clock()
                normalized, rejected, generated = decode(raw, name, sources, received)
                digest = archive(raw_dir, raw)
                for kind in KINDS:
                    rows[kind].extend(normalized[kind])
                status[name] = {"status":"partial" if rejected else "ok","received_at":received.isoformat(),
                                "generated_at":generated.isoformat(),"archive_sha256":digest,
                                "rows":{kind:len(normalized[kind]) for kind in KINDS if normalized[kind]},
                                "rejected":rejected}
                backoff.pop(name, None)
            except HTTPError as exc:
                status[name]={"status":"http_error","code":exc.code}
                if exc.code in (401,403,429) or 500 <= exc.code <= 599:
                    backoff[name]=fd.retry_deadline(exc,clock()).isoformat()
                    json_write(folder,"feed-backoff.json",backoff)
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
                status[name]={"status":"invalid_or_unavailable"}
        json_write(folder,"feed-backoff.json",backoff)
        if config.get("use_football_data"):
            try:
                native = fd_collect(folder, True, os.environ.get("FF_FD_TOKEN"), clock=clock,
                                    external={}, publish=False, verified_private_hosted=verified_private_hosted)
                for kind in KINDS:
                    rows[kind].extend(native["snapshot"].get(kind,[]))
                status[fd.PROVIDER] = {"status":"partial" if native["unavailable"] else "ok",
                                       "unavailable_competitions":native["unavailable"]}
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
                status[fd.PROVIDER]={"status":"not_ready_or_unavailable"}
        cups = {}
        if (config.get("bsd") or {}).get("cups"):
            # Europa and Conference League calendar and results (not in the Football-Data.org plan).
            try:
                found, cups = bsd.collect_cups(folder, config["bsd"], clock, os.environ.get(bsd.TOKEN_ENV), plan=plan,
                                               fetch=bsd_fetch, **({"sleep": sleep} if sleep else {}))
                for kind in ("fixture", "result", "coverage", "tactical"):
                    if kind != "tactical" or "tactical" in sources[bsd.PROVIDER][0]:  # Stats: reviewed use only.
                        rows[kind].extend(found.get(kind, []))
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,sqlite3.Error):
                cups = {"status": "not_ready_or_unavailable"}
            status[bsd.PROVIDER] = {**cups}
        if config.get("thesportsdb") is not None:  # Supercoppa Italiana: optional, never stops the cycle.
            try:
                found, status[tsdb.PROVIDER] = tsdb.collect(folder, config["thesportsdb"], clock, plan=plan,
                                                            fetch=tsdb_fetch, **({"sleep": sleep} if sleep else {}))
                for kind in ("fixture", "result", "coverage"):
                    rows[kind].extend(found[kind])
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
                status[tsdb.PROVIDER] = {"status": "not_ready_or_unavailable"}
        if config.get("odds") is not None:
            try:
                market, status[odds.PROVIDER]=odds.collect(
                    folder,config["odds"],rows["fixture"],os.environ.get("FF_ODDS_API_TOKEN"),clock)
                rows["market"].extend(market)
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
                status[odds.PROVIDER]={"status":"not_ready_or_unavailable"}
        if config.get("fdcouk_odds") is not None:
            try:
                market, status[fdcouk.PROVIDER]=fdcouk.collect(folder,config["fdcouk_odds"],rows["fixture"],clock)
                rows["market"].extend(market)
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
                status[fdcouk.PROVIDER]={"status":"not_ready_or_unavailable"}
            if config["fdcouk_odds"].get("results"):
                try:
                    known = recent_results(folder, clock(), fd.PROVIDER, days=fdcouk.season_days(clock()),
                                           confirmed_by=fdcouk.PROVIDER)
                    # Serie B: calendar and results from BSD, the CSV is their second origin.
                    known += [k for k in recent_results(folder, clock(), bsd.PROVIDER, days=fdcouk.season_days(clock()),
                                                        confirmed_by=fdcouk.PROVIDER) if k["competition"] in bsd.CUP_LEAGUES]
                    found, extra, outcome = fdcouk.collect_results(folder, config["fdcouk_odds"], known, clock)
                    rows["result"].extend(found)
                    rows["tactical"].extend(extra)
                    status[fdcouk.PROVIDER] = {**status.get(fdcouk.PROVIDER, {}), "season_results": outcome}
                    if outcome["status"] not in ("ok", "partial") and status[fdcouk.PROVIDER].get("status") == "ok":
                        status[fdcouk.PROVIDER]["status"] = "partial"
                except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,sqlite3.Error):
                    status.setdefault(fdcouk.PROVIDER, {})["season_results"] = {"status": "not_ready_or_unavailable"}
        lineup_ok = False
        for key, module, hook in (("api_football", apif, apif_fetch), ("bsd", bsd, bsd_fetch)):
            if config.get(key) is None or plan is None or not plan["issue"]:
                continue
            try:
                found, status[module.PROVIDER] = module.collect(
                    folder, config[key], rows["fixture"], plan, clock, os.environ.get(module.TOKEN_ENV),
                    fetch=hook, **({"sleep":sleep} if sleep else {}))
                if module is bsd and cups:
                    status[module.PROVIDER]["cups"] = cups
                rows["news"].extend(found["news"])
                rows["market"].extend(found["market"])
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,sqlite3.Error):
                status[module.PROVIDER]={"status":"not_ready_or_unavailable"}
            lineup_ok = lineup_ok or status[module.PROVIDER].get("status") in ("ok","partial")
        if plan is not None:
            # Wait for lineups only when a feed can deliver them; otherwise revise at once.
            plan["await_lineups"] = lineup_ok
        now = clock()
        if now < start:
            raise ValueError("Clock rollback during collection")
        result_origins = {sources[p][1] for p in configured if "result" in sources[p][0]}
        healthy_origins = {sources[p][1] for p in configured if "result" in sources[p][0]
                           and status.get(p,{}).get("status") in {"ok","partial"}}
        payload = {**rows,"generated_at":now.isoformat()}
        json_write(folder,"snapshot.json",payload)
        health = {"started_at":start.isoformat(),"collected_at":now.isoformat(),
                  "state":"collected","feeds":status,"configured_result_origins":len(result_origins),
                  "reachable_result_origins":len(healthy_origins),
                  "missing_feed_roles":sorted(k for k in ("fixture","result","tactical","player","news","market")
                                              if not any(k in sources[p][0] for p in configured)
                                              and k not in config.get("optional_feed_roles", [])),
                  "optional_feed_roles":sorted(config.get("optional_feed_roles", []))}
        json_write(folder,"autonomous-health.json",health)
        # Weekly live recalibration (owner 2026-12-21): the last saved one shapes every pick of the cycle.
        autocal.apply(autocal.load(folder))
        report = ff_daily.run(folder, now=clock(), competitions=configured_targets,
                              verified_private_hosted=verified_private_hosted, plan=plan, phase=label)
        if label == "night" and plan and plan.get("night_day"):
            # Sunday night, results in: refit the live family shifts and pick thresholds.
            try:
                entry = autocal.update(folder, clock(), plan["night_day"], rules=ff_daily.read(folder/"source-policy.json",100000))
                if entry:
                    health["autocal"] = {k: entry[k] for k in ("day", "n", "kept", "changes")}
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,sqlite3.Error):
                health["autocal"] = {"status": "failed"}
        # Bet of the day and virtual bankroll (owner 2026-12-21): built until the first leg kicks off.
        try:
            bet = giocata.update(folder, clock())
            if bet:
                health["giocata"] = {"day": bet["day"], "legs": len(bet.get("legs") or []), "stake": bet.get("stake")}
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,ZeroDivisionError,sqlite3.Error):
            health["giocata"] = {"status": "failed"}
        if schedule_mode == "scheduled":
            schedule.done(folder, plan)
        health.update(state="ok" if len(healthy_origins)>=2 and not health["missing_feed_roles"]
                      and not report["missing_or_partial_competitions"]
                      and all(x["status"]=="ok" for x in status.values()) else "degraded",
                      completed_at=clock().isoformat(),day=report["day"],
                      calendar_count=report["calendar_count"],scored_history=report["scored_history"],
                      predictions_added=report["predictions_added"],
                      missing_or_partial_competitions=report["missing_or_partial_competitions"],
                      **({"phase":label} if label else {}))
        json_write(folder,"autonomous-health.json",health)
        return health


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state",required=True)
    args = parser.parse_args()
    os.umask(0o077)
    health=run(args.state)
    print(ff_daily.j({k:health[k] for k in ("state","day","calendar_count","predictions_added","scored_history")}))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
