"""Opt-in Bzzoiro Sports Data (BSD) adapter: lineups, unavailable players and consensus odds.

Same contract as the API-Football adapter: lineups and absences are `news` rows
(context only, they do not change the model probabilities); the free consensus
1X2, over/under 1.5, 2.5 and 3.5 and both-teams-to-score prices are `market` rows with bookmaker
`bsd-consensus`; the model uses 1X2 and over/under 2.5, the others only as the market view of a pick.
Clubs are matched to Football-Data.org ids by kickoff time on matches already in
the store, never by name.

Per fixture the morning run reads `/events/{id}/lineups/` (it carries the
unavailable players) and `/events/{id}/odds/`; the pre-match run reads the
lineups until the confirmed teamsheet appears, then the odds once. Calls are
budgeted per UTC day (the provider quota resets at 00:00 UTC). Each run's
answers are archived in one compressed bundle under raw-bsd/.

Cups (from 2026-12-10, owner approval): Europa League and Conference League are not in the
Football-Data.org plan, so `collect_cups` reads their calendar and regulation-time results
from BSD itself (`fixture` and `result` rows, match ids `bsd-<event>`). Clubs are given their
Football-Data.org id when the domestic-league mappings above know them (so the cup profile
finds their league form); other clubs keep a `bsd-<team>` id and are read from the price.
"""
from collections import defaultdict
from datetime import datetime, timedelta
import hashlib
import json
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, Request

from ff_daily import LINEUP_FALLBACK, bounded_number, j, stamp
from ff_daily_apifootball import ROME, archive, derive, known_matches, link, load_state
from ff_daily_fd import NoRedirect, retry_deadline, write

HOST = "https://sports.bzzoiro.com"
BASE = "/api/v2"
PROVIDER = "bzzoiro-sports-data"
TOKEN_ENV = "FF_BSD_TOKEN"
STATE = "bsd-state.json"
RAW = "raw-bsd"
LIMIT = 6_000_000
BOOK = "bsd-consensus"
# BSD league ids (sports.bzzoiro.com/leagues/) for the Football-Data.org codes.
LEAGUES = {"PL": 1, "PPL": 2, "PD": 3, "SA": 4, "BL1": 5, "FL1": 6, "CL": 7, "DED": 10, "ELC": 12}
# Cups whose calendar and results come from BSD itself (no Football-Data.org fixture to link to).
# Competitions whose calendar and results come from BSD (config "cups"). Serie B (owner 2026-12-14)
# is a league: it follows this path only because Football-Data.org's free plan does not list it.
# Coppa Italia (owner 2026-12-16): Football-Data.org's free plan has no domestic cups.
# National cups (owner 2026-12-22): FA Cup, Carabao Cup, Copa del Rey, DFB-Pokal, Coupe de France,
# Taca de Portugal, Taca da Liga. BSD does not list the national super cups nor the KNVB Beker.
NATIONAL_CUPS = {"FAC": 39, "FLC": 40, "CDR": 41, "DFB": 43, "CDF": 44, "TDP": 92, "TDL": 93}
CUP_LEAGUES = {"EL": 8, "ECL": 83, "SB": 100, "CI": 42, **NATIONAL_CUPS}
BSD_LEAGUES = {"SB"}  # Of those, the leagues: their stats wait in the league queue (they have the CSV too).
ESTIMATED_DURATION = timedelta(minutes=115)  # As Football-Data.org: BSD lists no final whistle.
RESULT_DAYS = 3
RATING_PAGES = 6
SQUAD_REFRESH = timedelta(days=7)  # Season player totals of a club with absent players.
SQUAD_CALLS = 15  # At most this many squad reads a run, and never the last 100 calls of the day.  # Global ratings, best first, 500 a page: the cups' clubs are in the top 3,000.
TEAM_REFRESH = timedelta(days=7)
MAPPING_DAYS = 60
PAGE = 200
MAX_PAGES = 3
LINEUP_TRIES = 2  # Pre-match teamsheet reads per match (was 4): context only, not in the model.
SPACING = 0.5
OPEN = {"notstarted", "upcoming", "scheduled"}


class ApiError(Exception):
    def __init__(self, keys):
        super().__init__("BSD error")
        self.keys = keys


def get(url, token):
    request = Request(url, headers={"Authorization": f"Token {token}", "Accept": "application/json",
                                    "User-Agent": "FootballFirstResearch/1.0"})
    with build_opener(NoRedirect()).open(request, timeout=20) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("BSD response limit")
    return data


def validate(config):
    if not isinstance(config, dict) or set(config) - {"competitions", "daily_budget", "odds", "cups"}:
        raise ValueError("Invalid BSD configuration")
    comps = config.get("competitions")
    if (type(comps) is not list or not 1 <= len(comps) <= len(LEAGUES) or len(set(comps)) != len(comps)
            or not all(c in LEAGUES for c in comps)):
        raise ValueError("BSD competitions must be known codes")
    cups = config.get("cups", [])
    if type(cups) is not list or len(set(cups)) != len(cups) or not all(c in CUP_LEAGUES for c in cups):
        raise ValueError("BSD cups must be known cup codes")
    budget = config.get("daily_budget", 400)
    if type(budget) is not int or not 10 <= budget <= 7000:
        raise ValueError("BSD daily budget out of range")
    if type(config.get("odds", True)) is not bool:
        raise ValueError("BSD odds flag must be boolean")
    return comps, budget, config.get("odds", True)


def token_ok(token):
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_\-]{16,200}", token) is not None


class Client:
    """Budgeted, spaced calls; every raw answer goes into one archive bundle."""

    def __init__(self, state, budget, token, clock, fetch, sleep):
        self.state, self.budget, self.token = state, budget, token
        self.clock, self.fetch, self.sleep = clock, fetch, sleep
        self.bundle, self.calls = [], 0

    def call(self, path, params=None):
        now = self.clock()
        day = now.date().isoformat()
        if self.state.get("day") != day:
            self.state.update(day=day, used=0)
        if self.state["used"] >= self.budget:
            raise ApiError(["budget"])
        if self.calls:
            self.sleep(SPACING)
        self.state["used"] += 1  # Counted before the call: a failed call still spends quota.
        self.calls += 1
        url = f"{HOST}{BASE}{path}" + (f"?{urlencode(params)}" if params else "")
        raw = self.fetch(url, self.token)
        observed = self.clock()
        digest = hashlib.sha256(raw).hexdigest()
        self.bundle.append({"path": path, "params": params or {}, "observed_at": observed.isoformat(),
                            "sha256": digest, "body": raw.decode("utf-8")})
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("Malformed BSD response")
        if payload.get("error") is True:
            raise ApiError([str(payload.get("code") or payload.get("status") or "error")[:40]])
        return payload, digest, observed


def events(client, params):
    """All pages of /events/ for the given filters, as parsed fixtures."""
    out, rejected = [], 0
    for page in range(MAX_PAGES):
        payload, _, _ = client.call("/events/", {**params, "limit": PAGE, "offset": page * PAGE})
        results = payload.get("results")
        if type(results) is not list:
            raise ValueError("Malformed BSD event list")
        for item in results:
            try:
                out.append(bsd_event(item))
            except (KeyError, TypeError, ValueError, AttributeError):
                rejected += 1
        if not payload.get("next"):
            break
    return out, rejected


def bsd_event(item):
    values = (item["id"], item["league_id"], item["home_team_id"], item["away_team_id"])
    if not all(type(v) is int and v > 0 for v in values) or values[2] == values[3]:
        raise ValueError("Invalid BSD event")
    out = {"id": item["id"], "league": item["league_id"], "kickoff": stamp(item["event_date"]),
           "home": str(values[2]), "away": str(values[3]), "status": str(item.get("status", "")).lower()}
    if type(item.get("season_id")) is int and item["season_id"] > 0:
        out["season_id"] = item["season_id"]
    score = (item.get("home_score"), item.get("away_score"))  # Regulation time only (BSD docs).
    if all(type(v) is int and 0 <= v <= 40 for v in score):
        out["score"] = list(score)
    for side in ("home", "away"):
        team = item.get(f"{side}_team")
        name = team.get("name") if isinstance(team, dict) else team
        if isinstance(name, str) and name.strip():
            out[f"{side}_name"] = name.strip()[:60]
    return out


def season_of(kickoff):
    local = kickoff.astimezone(ROME)
    return str(local.year if local.month >= 7 else local.year - 1)


def club_ids(state):
    """BSD team id -> Football-Data.org id from every domestic mapping; ids mapped two ways are dropped."""
    seen = defaultdict(set)
    for entry in (state.get("teams") or {}).values():
        for team, fd_id in ((entry or {}).get("map") or {}).items():
            seen[team].add(fd_id)
    return {team: ids.pop() for team, ids in seen.items() if len(ids) == 1}


def followed(listed, code, mapped, ids):
    """National cups: only matches with a club of a followed league. The early rounds are hundreds
    of amateur matches: no model for them, and their statistics would use up the day's reads."""
    if code not in NATIONAL_CUPS:
        return listed
    return [e for e in listed if any(str(ids.get(e[s]) or mapped.get(e[s]) or "").startswith("fd-")
                                     for s in ("home", "away"))]


def cup_rows(listed, code, digest, observed, ids, now):
    """Fixtures and regulation-time results of one cup listing, with clubs on Football-Data.org ids."""
    fixtures, results = [], []
    proof = {"provider": PROVIDER, "observed_at": observed.isoformat(), "payload_hash": digest}
    for e in listed:
        home, away = (ids.get(e[s]) or f"bsd-{e[s]}" for s in ("home", "away"))
        if home == away:
            continue
        base = {**proof, "competition": code, "season": season_of(e["kickoff"]), "match_id": f"bsd-{e['id']}",
                "home": home, "away": away, "kickoff": e["kickoff"].isoformat(),
                "source_ref": f"{HOST}{BASE}/events/{e['id']}/"}
        if e["status"] in OPEN:
            fixtures.append({**base, "status": "SCHEDULED"})
        elif e["status"] in ("postponed", "cancelled"):
            fixtures.append({**base, "status": e["status"].upper()})
        elif e["status"] == "finished" and "score" in e:
            final = min(e["kickoff"] + ESTIMATED_DURATION, observed)
            if final > e["kickoff"]:
                results.append({**base, "status": "FINISHED", "actual_kickoff": base["kickoff"],
                                "final_at": final.isoformat(), "score": e["score"], "timing": "scheduled_estimate"})
    return fixtures, results


def news_row(fixture, team, digest, observed, path, kind, summary):
    return {"provider": PROVIDER, "observed_at": observed.isoformat(), "payload_hash": digest,
            "source_ref": f"{HOST}{BASE}{path}", "match_id": fixture["match_id"], "kickoff": fixture["kickoff"],
            "team": team, "kind": kind, "summary": summary[:500]}


def lineup_rows(payload, digest, fixture, api, observed):
    """Confirmed teamsheets only: predicted lineups are not evidence."""
    if payload.get("lineup_status") != "confirmed" or not isinstance(payload.get("lineups"), dict):
        return []
    rows = []
    for side, team in (("home", fixture["home"]), ("away", fixture["away"])):
        block = payload["lineups"].get(side)
        if not isinstance(block, dict):
            continue
        names = [p.get("name") for p in block.get("players") or [] if isinstance(p, dict) and p.get("name")]
        if len(names) != 11:
            continue
        summary = f"Modulo {block.get('formation') or '?'}. Titolari: " + ", ".join(str(n) for n in names)
        rows.append(news_row(fixture, team, digest, observed, f"/events/{api}/lineups/", "lineup", summary))
    return rows


def absence_rows(payload, digest, fixture, api, observed, seen):
    """Unavailable players not already reported for this match (`seen` holds their keys)."""
    block = payload.get("unavailable_players")
    if not isinstance(block, dict):
        return []
    rows = []
    for side, team in (("home", fixture["home"]), ("away", fixture["away"])):
        for p in block.get(side) or []:
            try:
                status = str(p.get("status") or "").lower()
                reason = str(p.get("reason") or "")[:120]
                name = str(p["name"])[:80]
                if not name:
                    continue
                key = f"{team}:{p.get('id') or name}:{status}"
                if key in seen:
                    continue
                kind = "suspension" if status == "suspended" or re.search(r"suspen|card", reason, re.I) else "injury"
                doubt = " (in dubbio)" if status == "doubtful" else ""
                row = news_row(fixture, team, digest, observed, f"/events/{api}/lineups/", kind,
                               f"{name}: {reason or 'assente'}{doubt}")
                if type(p.get("id")) is int:
                    row["player"] = f"bsd-{p['id']}"
                rows.append(row)
                seen.append(key)
            except (KeyError, TypeError, AttributeError):
                continue
    return rows


def squad_totals(payload):
    """{player id: (minutes, goals + assists)} and the club's top minutes and goals, from season totals."""
    players, goals, top = {}, 0, 0
    for r in payload.get("results") or []:
        if not isinstance(r, dict):
            continue
        pid = r.get("player_id")
        if pid is None and isinstance(r.get("player"), dict):
            pid = r["player"].get("id")
        minutes = r.get("minutes")
        if type(pid) is not int or not isinstance(minutes, (int, float)) or minutes < 0:
            continue
        g, a = r.get("goals") or 0, r.get("assists") or 0
        g, a = (g if isinstance(g, (int, float)) else 0), (a if isinstance(a, (int, float)) else 0)
        players[str(pid)] = [float(minutes), float(g + a)]
        goals += g
        top = max(top, minutes)
    return {"players": players, "goals": float(goals), "top_minutes": float(top)}


def absence_index(payload, squads, team_ids):
    """Share of each side's minutes and goal contributions missing (doubtful counts half)."""
    block = payload.get("unavailable_players")
    if not isinstance(block, dict):
        return None
    out = {}
    for side in ("home", "away"):
        squad = squads.get(str(team_ids.get(side)))
        listed = [p for p in block.get(side) or [] if isinstance(p, dict)]
        minutes = attack = 0.0
        known = 0
        for p in listed:
            stats = (squad or {}).get("players", {}).get(str(p.get("id")))
            if not stats:
                continue
            w = 0.5 if str(p.get("status") or "").lower() == "doubtful" else 1.0
            known += 1
            if squad["top_minutes"] > 0:
                minutes += w * stats[0] / squad["top_minutes"]
            if squad["goals"] > 0:
                attack += w * stats[1] / squad["goals"]
        out[side] = {"absent": len(listed), "with_stats": known, "squad": squad is not None,
                     "minutes": round(minutes, 3), "attack": round(min(attack, 1.0), 3)}
    return out


def odds_rows(payload, digest, fixture, api, observed):
    odds = payload.get("odds")
    if not isinstance(odds, dict) or not observed < stamp(fixture["kickoff"]):
        return []
    rows = []
    for market, keys in (("1X2_FT", ("home_win", "draw", "away_win")),
                         ("OU15_FT", ("over_15_goals", "under_15_goals")),
                         ("OU25_FT", ("over_25_goals", "under_25_goals")),
                         ("OU35_FT", ("over_35_goals", "under_35_goals")),
                         ("BTTS_FT", ("btts_yes", "btts_no"))):
        try:
            prices = [float(odds[k]) for k in keys]
        except (KeyError, TypeError, ValueError):
            continue
        if all(bounded_number(p, 1.01, 1000) for p in prices):
            rows.append({"provider": PROVIDER, "match_id": fixture["match_id"], "kickoff": fixture["kickoff"],
                         "observed_at": observed.isoformat(), "payload_hash": digest,
                         "source_ref": f"{HOST}{BASE}/events/{api}/odds/", "bookmaker": BOOK,
                         "market": market, "decimal": prices})
    return rows


CORNER_LINES = (7.5, 8.5, 9.5, 10.5, 11.5)
# Post-match statistics of cup matches (corners, cards, shots: the count models' history).
# Recent matches first; the season's older ones only while half the day's budget is unused.
STATS_PER_RUN, STATS_RECENT = 25, timedelta(days=RESULT_DAYS)
# League match stats (xG, shots, corners, cards) from the same endpoint, owner 2026-12-13: the
# season so far once, then the last days; at most LEAGUE_STATS_PER_DAY reads a day, after the
# cups, so forecasts and live scores keep their budget. Football-data.co.uk stays the other source.
LEAGUE_STATS_PER_DAY = 40  # Was 80 (owner 2026-12-20: the day's budget ran out).
STATS_PER_NIGHT = 70  # The night run reads the day's stats in one go (cups first, then leagues).


def stat_sides(payload):
    """The {home: {...}, away: {...}} block of a /stats/ answer, wherever it sits."""
    todo = [payload]
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            h, a = x.get("home"), x.get("away")
            if isinstance(h, dict) and isinstance(a, dict) and ("total_shots" in h or "corner_kicks" in h):
                return h, a
            todo.extend(v for v in x.values() if isinstance(v, (dict, list)))
        elif isinstance(x, list):
            todo.extend(v for v in x if isinstance(v, (dict, list)))
    return None


def stat_metrics(payload):
    sides = stat_sides(payload)
    if not sides:
        return {}
    h, a = sides
    out = {}
    for name, key, limit in (("shots", "total_shots", 500), ("shots_on_target", "shots_on_target", 500),
                             ("corners", "corner_kicks", 500), ("fouls", "fouls", 500),
                             ("possession_pct", "ball_possession", 100), ("xg", "expected_goals", 20)):
        values = [h.get(key), a.get(key)]
        if all(bounded_number(v, 0, limit) for v in values):
            out[name] = [float(v) for v in values]
    yellow, red = [h.get("yellow_cards"), a.get("yellow_cards")], [h.get("red_cards"), a.get("red_cards")]
    if all(type(v) is int and 0 <= v <= 20 for v in yellow):
        out["cards"] = [y + (r if type(r) is int and 0 <= r <= 5 else 0) for y, r in zip(yellow, red)]
    return out


def queue_league_stats(client, state, folder, comps, day, now, counts):
    """Queue finished league matches (Football-Data.org ids) for their BSD stats, one listing per
    league a day: the season so far the first time, then the last RESULT_DAYS days."""
    listed, seeded = state.setdefault("league_listed", {}), state.setdefault("league_seeded", [])
    known = None
    queue, done = state.setdefault("stats_queue", {}), set(state.get("stats_done", []))
    for code in comps:
        if code not in LEAGUES or listed.get(code) == day.isoformat():
            continue
        mapping = (state.get("teams", {}).get(code) or {}).get("map") or {}
        if not mapping:
            continue
        season = season_of(now)
        start = datetime(int(season), 7, 1).date() if code not in seeded else day - timedelta(days=RESULT_DAYS)
        past, _ = events(client, {"league_id": LEAGUES[code], "status": "finished",
                                  "date_from": start.isoformat(), "date_to": day.isoformat()})
        listed[code] = day.isoformat()
        if code not in seeded:
            seeded.append(code)
        known = known if known is not None else known_matches(folder)
        slots = {(m["home"], m["away"], stamp(m["kickoff"])): m for m in known if m["competition"] == code}
        for e in past:
            m = slots.get((mapping.get(e["home"]), mapping.get(e["away"]), e["kickoff"]))
            if m is None or m["match_id"] in done or m["match_id"] in queue:
                continue
            final = e["kickoff"] + ESTIMATED_DURATION
            if final > now:
                continue
            queue[m["match_id"]] = {"competition": code, "season": season_of(e["kickoff"]), "match_id": m["match_id"],
                                    "home": m["home"], "away": m["away"], "kickoff": e["kickoff"].isoformat(),
                                    "final_at": final.isoformat(), "api": e["id"]}
            counts["league_stats_queued"] += 1


def cup_stats(client, state, budget, now, counts, per_run=None):
    """Tactical rows for queued finished cup matches, within the run and budget limits."""
    queue, done = state.setdefault("stats_queue", {}), set(state.setdefault("stats_done", []))
    out = []
    # Cups first (they have no other stats source), then leagues; newest first within each.
    for mid, r in sorted(queue.items(), key=lambda kv: ("api" not in kv[1] and kv[1]["competition"] not in BSD_LEAGUES,
                                                         kv[1]["kickoff"]), reverse=True):
        if mid in done:
            continue
        recent = now - stamp(r["kickoff"]) <= STATS_RECENT
        room = state.get("used", 0) < budget * (0.75 if recent else 0.5)
        league = "api" in r or r["competition"] in BSD_LEAGUES
        daily = state.setdefault("league_stats", {})
        if daily.get("day") != now.astimezone(ROME).date().isoformat():
            daily.update(day=now.astimezone(ROME).date().isoformat(), reads=0)
        if counts["stat_reads"] >= (per_run or STATS_PER_RUN) or not room or league and daily["reads"] >= LEAGUE_STATS_PER_DAY:
            counts["stats_waiting"] += 1
            continue
        counts["stat_reads"] += 1
        daily["reads"] += league
        api = r["api"] if league else mid[4:]
        payload, digest, observed = client.call(f"/events/{api}/stats/")
        metrics = stat_metrics(payload)
        if metrics:
            out.append({**{k: r[k] for k in ("competition", "season", "match_id", "home", "away", "kickoff",
                                             "final_at")},
                        "provider": PROVIDER, "observed_at": observed.isoformat(), "payload_hash": digest,
                        "source_ref": f"{HOST}{BASE}/events/{api}/stats/", "metrics": metrics})
        if metrics or now - stamp(r["kickoff"]) > timedelta(hours=12):
            done.add(mid)
    state["stats_done"] = sorted(done)[-5000:]
    state["stats_queue"] = {k: v for k, v in queue.items() if k not in done}
    return out


def corner_rows(payload, digest, fixture, api, observed):
    """Consensus total-corners prices [over, under] per line from the free odds feed."""
    if not observed < stamp(fixture["kickoff"]):
        return []
    sides = defaultdict(dict)
    for r in payload.get("results") or []:
        if not isinstance(r, dict) or r.get("market") != "total_corners" or r.get("is_live") is True:
            continue
        line = r.get("line")
        line = line if isinstance(line, (int, float)) else r.get("handicap")
        outcome = str(r.get("outcome") or "").lower()
        if not isinstance(line, (int, float)) or float(line) not in CORNER_LINES or outcome not in ("over", "under"):
            continue
        price = r.get("decimal_odds")
        if bounded_number(price, 1.01, 1000):
            sides[float(line)][outcome] = float(price)
    return [{"provider": PROVIDER, "match_id": fixture["match_id"], "kickoff": fixture["kickoff"],
             "observed_at": observed.isoformat(), "payload_hash": digest,
             "source_ref": f"{HOST}{BASE}/odds/", "bookmaker": BOOK,
             "market": f"CORNERS{line}_FT", "decimal": [q["over"], q["under"]]}
            for line, q in sorted(sides.items()) if "over" in q and "under" in q]


LINE_KEY = re.compile(r"[a-z0-9_.\-]{3,40}")


def line_key(market, line):
    """Engine market key of a bookmaker over/under line, or None (owner 2026-12-20: price the
    markets the engine picks). Names are matched loosely: the feed's catalogue is logged in
    state["odds_catalog"] so the mapping can be checked against what it really lists."""
    m = str(market or "").lower()
    if not isinstance(line, (int, float)) or float(line) % 1 != 0.5 or not 0 < line < 40:
        return None
    if re.search(r"corner|card|booking|foul|offside|half|1st|2nd|period|minute|player|asian|handicap", m):
        return None
    side = "home" if re.search(r"home", m) else "away" if re.search(r"away", m) else None
    label = f"{float(line):g}"
    if re.search(r"shots?_on_target|_sot\b|^sot", m):
        return f"{side}_sot_over_{label}" if side else f"sot_over_{label}"
    if re.search(r"shot", m):
        return None
    if re.search(r"goal|total|over_under|^totals?$", m):
        return f"{side}_over_{label}" if side else f"goals_over_{label}"
    return None


def line_rows(payload, digest, fixture, api, observed, catalog):
    """Consensus over/under prices of every line the feed lists, as KEY:<engine key> rows [over, under]."""
    if not observed < stamp(fixture["kickoff"]):
        return []
    sides = defaultdict(dict)
    for r in payload.get("results") or []:
        if not isinstance(r, dict) or r.get("is_live") is True:
            continue
        market, outcome = str(r.get("market") or "")[:40], str(r.get("outcome") or "").lower()
        catalog[market] = catalog.get(market, 0) + 1
        line = r.get("line") if isinstance(r.get("line"), (int, float)) else r.get("handicap")
        key = line_key(market, line)
        price = r.get("decimal_odds")
        if key and LINE_KEY.fullmatch(key) and outcome in ("over", "under") and bounded_number(price, 1.01, 1000):
            sides[key][outcome] = float(price)
    return [{"provider": PROVIDER, "match_id": fixture["match_id"], "kickoff": fixture["kickoff"],
             "observed_at": observed.isoformat(), "payload_hash": digest, "source_ref": f"{HOST}{BASE}/odds/",
             "bookmaker": BOOK, "market": f"KEY:{key}", "decimal": [q["over"], q["under"]]}
            for key, q in sorted(sides.items()) if "over" in q and "under" in q]


def global_ratings(client, wanted, observed_day):
    """{BSD team id: global Elo rating} for the wanted clubs (status ok only), best first pages."""
    found = {}
    for page in range(RATING_PAGES):
        payload, _, observed = client.call("/ratings/", {"ordering": "global", "limit": 500, "offset": page * 500})
        results = payload.get("results")
        if type(results) is not list:
            raise ValueError("Malformed BSD ratings")
        for item in results:
            team = (item.get("team") or {}).get("id") if isinstance(item, dict) else None
            value = item.get("global_rating") if isinstance(item, dict) else None
            if (type(team) is int and item.get("global_rating_status") == "ok"
                    and isinstance(value, (int, float)) and 500 < value < 3000):
                found[str(team)] = [round(float(value), 1), observed.isoformat(),
                                    int(item.get("global_matches") or 0)]
        if wanted <= set(found) or not payload.get("next"):
            break
    return found


def cup_work(plan):
    """What a run does for the cups (owner 2026-12-20: save calls, results once at night).

    full: calendar, results, stats and ratings (no plan: legacy/manual runs).
    morning: calendar, results and ratings; post-match stats wait for the night.
    night: results and post-match stats; no ratings.
    prematch: only the calendar of the cups with a forecast due (keeps their fixture fresh).
    """
    label = (plan or {}).get("label")
    if plan is None or label in (None, "manual"):
        return "full"
    if "night" in str(label) or plan.get("night_day"):
        return "night"
    if "morning" in str(label) or plan.get("morning_day"):
        return "morning"
    return "prematch"


def collect_cups(folder, config, clock, token, fetch=None, sleep=time.sleep, plan=None):
    """Calendar (Rome yesterday to tomorrow) and results of the configured cups.

    Returns ({"fixture", "result", "coverage"}, status); never raises for provider trouble.
    The whole season's results are read once (cup base rates and history), then the last days.
    `plan` (the scheduled phase) limits the work, see cup_work.
    """
    work = cup_work(plan)
    comps, budget, _ = validate(config)
    cups = config.get("cups") or []
    rows = {"fixture": [], "result": [], "coverage": [], "tactical": []}
    if not cups:
        return rows, {"status": "off"}
    if not token_ok(token):
        return rows, {"status": "credential_missing"}
    now = clock()
    state = load_state(folder, STATE)
    if state.get("backoff_until") and stamp(state["backoff_until"]) > now:
        return rows, {"status": "backoff"}
    if work == "prematch":
        due = set((plan or {}).get("prematch") or [])
        cal = {f["match_id"]: f["competition"] for f in state.get("cup_calendar", [])}
        listed_today = [c for c in cups if any(cal.get(m) == c for m in due)]
        # The others keep this morning's scan report (no call): their coverage stays known.
        today_iso = now.astimezone(ROME).date().isoformat()
        rows["coverage"] += [r for c, r in (state.get("cup_coverage") or {}).items()
                             if c in cups and c not in listed_today and r.get("day") == today_iso]
        cups = listed_today
        if not cups:
            return rows, {"status": "ok", "calls": 0, "work": work, "used_today": state.get("used", 0),
                          "budget": budget, "errors": []}
    client = Client(state, budget, token, clock, fetch or get, sleep)
    day = now.astimezone(ROME).date()
    errors, counts = set(), defaultdict(int)
    teams = state.setdefault("teams", {})
    names = state.setdefault("names", {})
    try:
        # Clubs of the covered leagues: refresh a stale domestic mapping so cup clubs get their ids.
        known = None
        for code in (comps if work != "prematch" else []):
            entry = teams.get(code) or {}
            if entry.get("at") and now - stamp(entry["at"]) <= TEAM_REFRESH:
                continue
            known = known if known is not None else known_matches(folder)
            past, _ = events(client, {"league_id": LEAGUES[code], "status": "finished",
                                      "date_from": (day - timedelta(days=MAPPING_DAYS)).isoformat(),
                                      "date_to": (day - timedelta(days=1)).isoformat()})
            teams[code] = {"map": derive(code, past, known), "at": now.isoformat()}
        # A club keeps the id it was first given: a match stored under two ids would be a conflict.
        mapped, ids = club_ids(state), state.setdefault("cup_ids", {})
        season = season_of(now)
        for code in cups:
            league = CUP_LEAGUES[code]
            listed, rejected = events(client, {"league_id": league,
                                               "date_from": (day - timedelta(days=1)).isoformat(),
                                               "date_to": (day + timedelta(days=1)).isoformat()})
            digest, observed = client.bundle[-1]["sha256"], stamp(client.bundle[-1]["observed_at"])
            if work == "prematch":  # Calendar only: results and stats come with the night run.
                past, bad = [], 0
            elif state.get("cup_seasons", {}).get(code) != season:
                start = datetime(int(season), 7, 1).date()
                past, bad = events(client, {"league_id": league, "status": "finished",
                                            "date_from": start.isoformat(), "date_to": day.isoformat()})
                state.setdefault("cup_seasons", {})[code] = season
            else:
                past, bad = events(client, {"league_id": league, "status": "finished",
                                            "date_from": (day - timedelta(days=RESULT_DAYS)).isoformat(),
                                            "date_to": day.isoformat()})
            rejected += bad
            listed, past = (followed(x, code, mapped, ids) for x in (listed, past))
            counts["rejected_fixtures"] += rejected
            state.setdefault("event_season", {}).update(
                {str(e["id"]): e["season_id"] for e in listed if e.get("season_id")})
            for e in listed + past:
                for side in ("home", "away"):
                    ids.setdefault(e[side], mapped.get(e[side]) or f"bsd-{e[side]}")
            for e in listed + past:
                for side in ("home", "away"):
                    club = ids.get(e[side]) or f"bsd-{e[side]}"
                    if e.get(f"{side}_name") and not club.startswith("fd-"):
                        names[club] = e[f"{side}_name"]
            fixtures, _ = cup_rows(listed, code, digest, observed, ids, now)
            done_digest, done_at = client.bundle[-1]["sha256"], stamp(client.bundle[-1]["observed_at"])
            _, results = cup_rows(past, code, done_digest, done_at, ids, now)
            listed_results = cup_rows(listed, code, digest, observed, ids, now)[1]
            have = {r["match_id"] for r in results}
            results += [r for r in listed_results if r["match_id"] not in have]
            rows["fixture"] += fixtures
            rows["result"] += results
            queue = state.setdefault("stats_queue", {})
            if work != "prematch" and code not in state.setdefault("stats_seeded", []):  # Season so far, once.
                start = datetime(int(season), 7, 1).date()
                every, _ = events(client, {"league_id": league, "status": "finished",
                                           "date_from": start.isoformat(), "date_to": day.isoformat()})
                results_all = cup_rows(followed(every, code, mapped, ids), code, client.bundle[-1]["sha256"],
                                       stamp(client.bundle[-1]["observed_at"]), ids, now)[1]
                state["stats_seeded"].append(code)
            else:
                results_all = []
            for r in results + results_all:
                if r["match_id"] not in state.get("stats_done", []):
                    queue[r["match_id"]] = {k: r[k] for k in ("competition", "season", "match_id", "home", "away",
                                                              "kickoff", "final_at")}
            calendar = [f for f in state.get("cup_calendar", []) if f["competition"] != code]
            state["cup_calendar"] = calendar + [{k: f[k] for k in ("match_id", "competition", "home", "away",
                                                                   "kickoff", "status")} for f in fixtures]
            counts["fixtures"] += len(fixtures)
            counts["results"] += len(results)
            counts["mapped_clubs"] += sum(1 for f in fixtures for s in ("home", "away") if f[s].startswith("fd-"))
            report = {"provider": PROVIDER, "observed_at": observed.isoformat(), "payload_hash": digest,
                      "competition": code, "day": day.isoformat(),
                      "status": "PARTIAL" if rejected else "COMPLETE", "source_ref": f"{HOST}{BASE}/events/"}
            rows["coverage"].append(report)
            state.setdefault("cup_coverage", {})[code] = report
        if work in ("full", "night"):  # Post-match stats: once a day, with the results.
            queue_league_stats(client, state, folder, comps, day, now, counts)
            rows["tactical"] = cup_stats(client, state, budget, now, counts, per_run=STATS_PER_NIGHT)
        counts["stat_rows"] = len(rows["tactical"])
        # Cross-league Elo of the cups' clubs, once a day (challenger profile, ff_daily_cup.elo_profile).
        wanted = {e for f in rows["fixture"] for e in (f["home"], f["away"])}
        teams_wanted = {t for t, club in ids.items() if club in wanted}
        if (work in ("full", "morning") and teams_wanted
                and (state.get("global") or {}).get("day") != day.isoformat()):
            state["global"] = {"day": day.isoformat(), "ratings": global_ratings(client, teams_wanted, day)}
            counts["rated_clubs"] = len(teams_wanted & set(state["global"]["ratings"]))
    except ApiError as exc:
        errors.update(exc.keys)
    except HTTPError as exc:
        errors.add(f"http_{exc.code}")
        if exc.code in (401, 429) or 500 <= exc.code <= 599:
            state["backoff_until"] = retry_deadline(exc, clock()).isoformat()
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        errors.add("invalid_or_unavailable")
    if len(names) > 3000:  # Bounded state file.
        state["names"] = dict(list(names.items())[-3000:])
    digest = archive(folder, client.bundle, RAW)
    write(folder, STATE, (j(state) + "\n").encode())
    status = "ok" if not errors else "partial" if rows["fixture"] or rows["result"] else "api_error"
    return rows, {"status": status, "calls": client.calls, "work": work, "used_today": state.get("used", 0),
                  "budget": budget,
                  "errors": sorted(errors), "archive_sha256": digest, **counts}


def weigh_absences(client, state, payload, mid, api, observed, counts):
    """Absence index of one match from its unavailable list and the clubs' season player totals."""
    block = payload.get("unavailable_players")
    lineups = payload.get("lineups") if isinstance(payload.get("lineups"), dict) else {}
    if not isinstance(block, dict) or not any(block.get(s) for s in ("home", "away")):
        return
    team_ids = {s: (lineups.get(s) or {}).get("team_id") for s in ("home", "away")}
    season = state.get("event_season", {}).get(str(api))
    squads = state.setdefault("squads", {})
    for side, team in team_ids.items():
        if type(team) is not int or not block.get(side) or not season:
            continue
        old = squads.get(str(team))
        if old and observed - stamp(old["at"]) <= SQUAD_REFRESH:
            continue
        if counts["squad_reads"] >= SQUAD_CALLS or state.get("used", 0) >= client.budget - 100:
            counts["squad_skipped"] += 1
            continue
        counts["squad_reads"] += 1
        body, _, seen_at = client.call(f"/teams/{team}/player-stats/", {"season_id": season})
        squads[str(team)] = {**squad_totals(body), "at": seen_at.isoformat()}
    index = absence_index(payload, squads, team_ids)
    if index:
        state.setdefault("absence_index", {})[mid] = {**index, "at": observed.isoformat()}
    for key, limit in (("absence_index", 400), ("squads", 600), ("event_season", 3000)):
        if len(state.get(key, {})) > limit:  # Bounded state file.
            state[key] = dict(list(state[key].items())[-limit:])


def collect(folder, config, calendar, plan, clock, token, fetch=None, sleep=time.sleep):
    """Return ({"news": [...], "market": [...]}, status). Never raises for provider trouble."""
    comps, budget, with_odds = validate(config)
    comps = comps + [c for c in config.get("cups") or [] if c not in comps]
    rows = {"news": [], "market": []}
    if not token_ok(token):
        return rows, {"status": "credential_missing"}
    now = clock()
    state = load_state(folder, STATE)
    if state.get("backoff_until") and stamp(state["backoff_until"]) > now:
        return rows, {"status": "backoff"}
    day = now.astimezone(ROME).date()
    today = [f for f in calendar if f["competition"] in comps and f["status"] == "SCHEDULED"
             and stamp(f["kickoff"]).astimezone(ROME).date() == day and now < stamp(f["kickoff"])]
    by_mid = {f["match_id"]: f for f in today}
    if state.get("fixtures_day") != day.isoformat():
        state.update(fixtures_day=day.isoformat(), fixtures={}, lineup_tries={}, odds_done=[],
                     leagues_done=[], absences={}, morning_done=[])
    client = Client(state, budget, token, clock, fetch or get, sleep)
    teams = state.setdefault("teams", {})
    errors, counts = set(), defaultdict(int)
    morning = plan.get("morning_day") is not None or plan.get("label") == "manual"
    wanted = set(plan.get("prematch", [])) & set(by_mid)
    leagues = sorted({by_mid[m]["competition"] for m in (by_mid if morning else wanted)})

    try:
        for code in leagues:
            if code in state["leagues_done"]:
                continue
            if code in CUP_LEAGUES:  # Calendar came from BSD: the event id is in the match id.
                for f in today:
                    if f["competition"] == code and f["match_id"].startswith("bsd-"):
                        state["fixtures"][f["match_id"]] = int(f["match_id"][4:])
                state["leagues_done"].append(code)
                continue
            league = LEAGUES[code]
            # The Rome day starts on the previous UTC date.
            listed, rejected = events(client, {"league_id": league,
                                               "date_from": (day - timedelta(days=1)).isoformat(),
                                               "date_to": day.isoformat()})
            counts["rejected_fixtures"] += rejected
            seasons = state.setdefault("event_season", {})
            seasons.update({str(e["id"]): e["season_id"] for e in listed if e.get("season_id")})
            mapping = teams.get(code, {}).get("map", {})
            fresh = teams.get(code, {}).get("at")
            unmapped = any(f["home"] not in mapping or f["away"] not in mapping for f in listed)
            if unmapped and (fresh is None or now - stamp(fresh) > timedelta(hours=20)) or (
                    fresh is not None and now - stamp(fresh) > TEAM_REFRESH):
                past, _ = events(client, {"league_id": league, "status": "finished",
                                          "date_from": (day - timedelta(days=MAPPING_DAYS)).isoformat(),
                                          "date_to": (day - timedelta(days=1)).isoformat()})
                mapping = derive(code, past + listed, known_matches(folder, today))
                teams[code] = {"map": mapping, "at": now.isoformat()}
            state["fixtures"].update(link(listed, mapping, [f for f in today if f["competition"] == code]))
            state["leagues_done"].append(code)
        todo = []
        if morning:
            todo += [(m, "morning") for m in sorted(by_mid) if m not in state["morning_done"]]
        todo += [(m, "prematch") for m in sorted(wanted, key=lambda m: (by_mid[m]["kickoff"], m))]
        for mid, step in todo:
            api, fixture = state["fixtures"].get(mid), by_mid[mid]
            if api is None:
                counts["unlinked"] += 1
                continue
            seen = state["absences"].setdefault(mid, [])
            have = False
            tries = state["lineup_tries"].get(mid, 0)
            if step == "morning" or tries < LINEUP_TRIES:
                payload, digest, observed = client.call(f"/events/{api}/lineups/")
                if step == "prematch":
                    state["lineup_tries"][mid] = tries + 1
                found = lineup_rows(payload, digest, fixture, api, observed)
                rows["news"].extend(found)
                counts["lineups"] += len(found)
                have = len(found) == 2
                absent = absence_rows(payload, digest, fixture, api, observed, seen)
                rows["news"].extend(absent)
                counts["absences"] += len(absent)
                weigh_absences(client, state, payload, mid, api, observed, counts)
            late = stamp(fixture["kickoff"]) - clock() <= LINEUP_FALLBACK
            ready = step == "morning" or have or late or tries + 1 >= LINEUP_TRIES
            if with_odds and ready and (step == "morning" or mid not in state["odds_done"]):
                payload, digest, observed = client.call(f"/events/{api}/odds/")
                found = odds_rows(payload, digest, fixture, api, observed)
                rows["market"].extend(found)
                counts["quotes"] += len(found)
                # Total corners: not in the match summary above; free consensus rows of the feed.
                # Morning only (owner 2026-12-20): the pre-match run refreshes 1X2 and goals prices.
                # Every market in one call (owner 2026-12-20): corners plus the bookmaker's lines of
                # team goals, totals and shots on target, so picks are priced on lines really offered.
                if step == "morning":
                    payload, digest, observed = client.call("/odds/", {"event_id": api, "is_live": "false",
                                                                       "limit": 200})
                    found = corner_rows(payload, digest, fixture, api, observed)
                    if not found and payload.get("next"):  # Corners beyond the first page: ask for them.
                        payload2, digest2, observed2 = client.call("/odds/", {
                            "event_id": api, "market": "total_corners", "is_live": "false", "limit": 50})
                        found = corner_rows(payload2, digest2, fixture, api, observed2)
                    rows["market"].extend(found)
                    counts["corner_quotes"] += len(found)
                    catalog = state.setdefault("odds_catalog", {})
                    lines = line_rows(payload, digest, fixture, api, observed, catalog)
                    rows["market"].extend(lines)
                    counts["line_quotes"] += len(lines)
                    if len(catalog) > 200:
                        state["odds_catalog"] = dict(sorted(catalog.items(), key=lambda kv: -kv[1])[:200])
                if step == "prematch":
                    state["odds_done"].append(mid)
            if step == "morning":
                state["morning_done"].append(mid)
    except ApiError as exc:
        errors.update(exc.keys)
    except HTTPError as exc:
        errors.add(f"http_{exc.code}")
        if exc.code in (401, 429) or 500 <= exc.code <= 599:
            state["backoff_until"] = retry_deadline(exc, clock()).isoformat()
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        errors.add("invalid_or_unavailable")
    digest = archive(folder, client.bundle, RAW)
    write(folder, STATE, (j(state) + "\n").encode())
    status = "ok" if not errors else "partial" if client.calls > 1 else "api_error"
    return rows, {"status": status, "calls": client.calls, "used_today": state.get("used", 0),
                  "budget": budget, "errors": sorted(errors), "linked_fixtures": len(state["fixtures"]),
                  "archive_sha256": digest, **counts}
