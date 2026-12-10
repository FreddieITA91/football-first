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


def parse(payload, wanted, at):
    found = {}
    for item in payload.get("results") or []:
        if not isinstance(item, dict):
            continue
        api = item.get("id") if type(item.get("id")) is int else item.get("event_id")
        score = (item.get("home_score"), item.get("away_score"))
        if api not in wanted or not all(type(v) is int and 0 <= v <= 40 for v in score):
            continue
        minute = item.get("current_minute")
        found[wanted[api]] = {"score": list(score), "minute": minute if type(minute) is int else None,
                              "period": str(item.get("period") or item.get("status") or "")[:20], "at": at,
                              "state": "live"}
    return found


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
    rows = in_play(data.get("rows") or [], now)
    keep = {r["id"] for r in data.get("rows") or [] if r.get("origin") == "live" and r.get("hit") is None
            and r.get("date", "") >= (now - timedelta(days=1)).date().isoformat()}
    matches = {k: v for k, v in (old.get("matches") or {}).items() if k in keep}
    out = {"day": day, "calls": calls, "at": old.get("at"), "matches": matches}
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
                    payload = payload if isinstance(payload, dict) else {}
                    found.update(parse(payload, wanted, at))
                    if len(found) == len(wanted) or not payload.get("next"):
                        break
                for api, rid in wanted.items():  # Gone from the live list: over (or not started).
                    if rid not in found and rid in matches and matches[rid]["state"] == "live":
                        matches[rid] = {**matches[rid], "state": "ended"}
                matches.update(found)
                out["at"] = at
                status = f"ok {len(found)}/{len(wanted)}"
            except (OSError, ValueError, TypeError):
                status = "unavailable"
    elif rows:
        status = "credential_missing"
    Path(site_dir, "live.json").write_text(json.dumps(out, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return status


if __name__ == "__main__":
    args = sys.argv[1:]
    print("Live scores:", run(args[0], args[1], args[2] if len(args) > 2 else None,
                              datetime.now(timezone.utc), os.environ.get(bsd.TOKEN_ENV)))
