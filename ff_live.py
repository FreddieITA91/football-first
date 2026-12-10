"""Live score of the day's forecast matches for the dashboard (Bzzoiro /events/live/).

Usage: python3 ff_live.py <state dir> <site dir> [published live.json]
Writes <site dir>/live.json: {"day", "calls", "at", "matches": {row id: {...}}}.

Budget: the engine's own Bzzoiro calls come first. One call per run, and only while a forecast
match is in play; never more than LIVE_MAX a day, and never when the engine's count for the day
plus the live calls would come within RESERVE of the daily budget. The live count is carried in
the published live.json, so this step needs no state of its own. Prints counts only.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import ff_daily_bsd as bsd

LIVE_MAX = 60
# Up to LIVE_EXTRA a day (long weekend days) only with plenty left: the engine's count, what it
# may still need and the live calls all within half the daily budget, the other half kept free
# for the engine and later features (owner 2026-12-10).
LIVE_EXTRA, ABUNDANT = 80, 0.5
# Calls kept free for the engine: what it may still need today (about 6 a match still to play:
# lineup tries, odds, corners, squad reads) plus a fixed margin for lists and results.
PER_MATCH, MARGIN = 6, 60
PAGES = 3  # /events/live/ lists every live match in the world, 200 a page.
BEFORE, AFTER = timedelta(minutes=5), timedelta(minutes=150)
# A match over but without a score here (missed by the live list) is read from the league's
# finished results: one call per competition, at most every RETRY, until the engine's own
# result settles it (the night run collects results).
OVER, RETRY = timedelta(minutes=130), timedelta(minutes=30)


def load(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return default


def in_play(rows, now):
    """Live forecast rows whose match may be in play now, without a settled result."""
    out = []
    for r in rows:
        try:
            kick = datetime.fromisoformat(r["kickoff"])
        except (KeyError, TypeError, ValueError):
            continue
        if r.get("origin") == "live" and r.get("hit") is None and kick - BEFORE <= now <= kick + AFTER:
            out.append(r)
    return out


def event_ids(rows, state):
    """{BSD event id: dashboard row id}: cup matches carry it, league ones were linked by the adapter."""
    linked = state.get("fixtures") or {}
    out = {}
    for r in rows:
        mid = str(r.get("match_id") or "")
        api = int(mid[4:]) if mid.startswith("bsd-") and mid[4:].isdigit() else linked.get(mid)
        if type(api) is int:
            out[api] = r["id"]
    return out


def items_of(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("results", "events", "matches", "data"):
            if isinstance(payload.get(key), list):
                return payload[key]
    return []


def score_of(item):
    pairs = [(item.get("home_score"), item.get("away_score"))]
    for key in ("score", "scores", "current_score"):
        v = item.get(key)
        if isinstance(v, dict):
            pairs.append((v.get("home"), v.get("away")))
        elif isinstance(v, str) and "-" in v:
            a, _, b = v.partition("-")
            pairs.append((int(a) if a.strip().isdigit() else None, int(b) if b.strip().isdigit() else None))
    for h, a in pairs:
        if all(type(x) is int and 0 <= x <= 40 for x in (h, a)):
            return [h, a]
    return None


def id_of(item):
    for v in (item.get("id"), item.get("event_id"), (item.get("event") or {}).get("id")
              if isinstance(item.get("event"), dict) else None):
        if type(v) is int:
            return v
    return None


def shape(payload):
    """Field names only (no values) of the live answer, to check the format from the page."""
    top = sorted(payload)[:20] if isinstance(payload, dict) else type(payload).__name__
    first = next((i for i in items_of(payload) if isinstance(i, dict)), {})
    return {"top": top, "item": sorted(first)[:40], "items": len(items_of(payload))}


def parse(payload, wanted, at):
    found = {}
    for item in items_of(payload):
        if not isinstance(item, dict):
            continue
        api, score = id_of(item), score_of(item)
        if api not in wanted or score is None:
            continue
        minute = item.get("current_minute", item.get("minute"))
        found[wanted[api]] = {"score": score, "minute": minute if type(minute) is int else None,
                              "period": str(item.get("period") or item.get("status") or "")[:20], "at": at,
                              "state": "ended" if str(item.get("period") or "").upper() in ("FT", "AET", "PEN")
                              or str(item.get("status") or "").lower() == "finished" else "live"}
    return found


def unscored(rows, matches, now):
    """Live rows over by now (within a day) that have neither a result nor a final score here."""
    out = []
    for r in rows:
        try:
            kick = datetime.fromisoformat(r["kickoff"])
        except (KeyError, TypeError, ValueError):
            continue
        seen = matches.get(r["id"]) or {}
        if (r.get("origin") == "live" and r.get("hit") is None and r.get("score_ft") is None
                and now - timedelta(days=1) <= kick <= now - OVER and seen.get("state") != "ended"):
            out.append(r)
    return out


def allowed(calls, engine_need, budget):
    """May one more live call be made? engine_need: calls used today plus those still needed."""
    if engine_need + calls + 1 > budget:
        return False
    if calls < LIVE_MAX:
        return True
    return calls < LIVE_EXTRA and engine_need + calls + 1 <= budget * ABUNDANT


def reserve(rows, now):
    """Calls the engine may still need today: its matches not yet kicked off, plus a margin."""
    later = 0
    for r in rows:
        try:
            later += r.get("origin") == "live" and datetime.fromisoformat(r["kickoff"]) > now \
                and r.get("date") == now.date().isoformat()
        except (KeyError, TypeError, ValueError):
            continue
    return PER_MATCH * later + MARGIN


def run(state_dir, site_dir, published, now, token, fetch=bsd.get):
    data = load(Path(site_dir) / "data.json", {})
    old = load(published, {}) if published else {}
    day = now.date().isoformat()
    calls = old.get("calls", 0) if old.get("day") == day else 0
    every = data.get("rows") or []
    rows = in_play(every, now)
    keep = {r["id"] for r in data.get("rows") or [] if r.get("origin") == "live" and r.get("hit") is None
            and r.get("date", "") >= (now - timedelta(days=1)).date().isoformat()}
    matches = {k: v for k, v in (old.get("matches") or {}).items() if k in keep}
    out = {"day": day, "calls": calls, "at": old.get("at"), "matches": matches,
           "recovered_at": {k: v for k, v in (old.get("recovered_at") or {}).items() if old.get("day") == day}}
    status = "idle"
    if rows and bsd.token_ok(token):
        state = load(Path(state_dir) / "checkpoint" / bsd.STATE, {})
        engine = state.get("used", 0) if state.get("day") == day else 0
        config = load(Path(state_dir) / "config" / "autonomous.json", {})
        budget = (config.get("bsd") or {}).get("daily_budget", 400)
        wanted = event_ids(rows, state)
        if not wanted:
            status = "unlinked"
        elif not allowed(calls, engine + reserve(data.get("rows") or [], now), budget):
            status = "budget_reserved_for_engine"
        else:
            try:
                at, found = now.isoformat(), {}
                for page in range(PAGES):  # A busy Saturday can have more than 200 matches live.
                    if not allowed(out["calls"], engine + reserve(data.get("rows") or [], now), budget):
                        break
                    out["calls"] += 1
                    raw = fetch(f"{bsd.HOST}{bsd.BASE}/events/live/?" + urlencode({"limit": 200, "offset": page * 200}),
                                token)
                    payload = json.loads(raw)
                    found.update(parse(payload, wanted, at))
                    if page == 0:
                        out["shape"] = shape(payload)
                    if len(found) == len(wanted) or not (isinstance(payload, dict) and payload.get("next")):
                        break
                for api, rid in wanted.items():  # Gone from the live list: over (or not started).
                    if rid not in found and rid in matches and matches[rid]["state"] == "live":
                        matches[rid] = {**matches[rid], "state": "ended"}
                matches.update(found)
                out["at"] = at
                status = f"ok {len(found)}/{len(wanted)}"
                out["status"] = status
            except (OSError, ValueError, TypeError):
                status = "unavailable"
    elif rows:
        status = "credential_missing"
    late = unscored(every, matches, now)
    if late and bsd.token_ok(token):
        status += " · " + recover(state_dir, late, every, out, now, token, fetch)
    out["quota"] = quota(state_dir, out["calls"], now)
    Path(site_dir, "live.json").write_text(json.dumps(out, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return status


def quota(state_dir, calls, now):
    """The day's Bzzoiro use for the page's gauge: the engine's calls, the live ones, the budget."""
    state = load(Path(state_dir) / "checkpoint" / bsd.STATE, {})
    engine = state.get("used", 0) if state.get("day") == now.date().isoformat() else 0
    budget = ((load(Path(state_dir) / "config" / "autonomous.json", {}).get("bsd")) or {}).get("daily_budget", 400)
    return {"engine": engine, "live": calls, "limit": budget}


def recover(state_dir, late, every, out, now, token, fetch):
    """Final scores of matches the live list missed, from each competition's finished results."""
    state = load(Path(state_dir) / "checkpoint" / bsd.STATE, {})
    day = now.date().isoformat()
    engine = state.get("used", 0) if state.get("day") == day else 0
    budget = ((load(Path(state_dir) / "config" / "autonomous.json", {}).get("bsd")) or {}).get("daily_budget", 400)
    wanted, found = event_ids(late, state), {}
    codes = sorted({r["id"].split("-")[0] for r in late})
    for code in codes:
        league = bsd.CUP_LEAGUES.get(code) or bsd.LEAGUES.get(code)
        last = out["recovered_at"].get(code)
        if league is None or (last and now - datetime.fromisoformat(last) < RETRY):
            continue
        if not allowed(out["calls"], engine + reserve(every, now), budget):
            return "recover_budget_reserved"
        out["calls"] += 1
        out["recovered_at"][code] = now.isoformat()
        start = min(r["kickoff"][:10] for r in late if r["id"].startswith(code + "-"))
        try:
            raw = fetch(f"{bsd.HOST}{bsd.BASE}/events/?" + urlencode(
                {"league_id": league, "status": "finished", "date_from": start, "date_to": day, "limit": 200}), token)
            for rid, m in parse(json.loads(raw), wanted, now.isoformat()).items():
                found[rid] = {**m, "state": "ended", "period": "FT", "minute": None}
        except (OSError, ValueError, TypeError):
            continue
    out["matches"].update(found)
    return f"recovered {len(found)}/{len(wanted)}"


if __name__ == "__main__":
    args = sys.argv[1:]
    print("Live scores:", run(args[0], args[1], args[2] if len(args) > 2 else None,
                              datetime.now(timezone.utc), os.environ.get(bsd.TOKEN_ENV)))
