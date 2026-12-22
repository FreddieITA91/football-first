"""Opt-in API-Football (api-sports.io) adapter: lineups, absences and odds.

Pre-match context only. Lineups and absences are stored as `news` rows (context,
they do not change the model probabilities); odds are `market` rows like the
other books. Clubs are matched to Football-Data.org ids by kickoff time on
matches already in the store, never by name.

Calls are budgeted per UTC day (the provider quota resets at 00:00 UTC) and
spaced for the free plan rate limit. Each run's responses are archived in one
compressed bundle under raw-apif/.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import re
import sqlite3
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, Request
from zoneinfo import ZoneInfo

from ff_daily import LINEUP_FALLBACK, bounded_number, identifier, j, read, root_dir, stamp
from ff_daily_fd import NoRedirect, retry_deadline, write

HOST = "https://v3.football.api-sports.io"
PROVIDER = "api-football"
TOKEN_ENV = "FF_APIF_TOKEN"
STATE = "apif-state.json"
RAW = "raw-apif"
LIMIT = 6_000_000
STATE_LIMIT = 4_000_000  # Over it the state reads as empty: quota, club ids and queues would restart.
ROME = ZoneInfo("Europe/Rome")
# API-Football league ids for the Football-Data.org competition codes.
LEAGUES = {"PL": 39, "PD": 140, "SA": 135, "BL1": 78, "FL1": 61, "DED": 88, "PPL": 94, "ELC": 40, "CL": 2}
TEAM_REFRESH = timedelta(days=7)
LINEUP_TRIES = 4
MIN_VOTES = 2
SPACING = 6.5  # Free plan: 10 requests per minute.


class ApiError(Exception):
    """The provider answered 200 with an `errors` object (plan, token, quota...)."""

    def __init__(self, keys):
        super().__init__("API-Football error")
        self.keys = keys


def get(url, token):
    request = Request(url, headers={"x-apisports-key": token, "Accept": "application/json",
                                    "User-Agent": "FootballFirstResearch/1.0"})
    with build_opener(NoRedirect()).open(request, timeout=20) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("API-Football response limit")
    return data


def validate(config):
    if not isinstance(config, dict) or set(config) - {"competitions", "daily_budget", "season", "odds"}:
        raise ValueError("Invalid API-Football configuration")
    comps = config.get("competitions")
    if (type(comps) is not list or not 1 <= len(comps) <= len(LEAGUES) or len(set(comps)) != len(comps)
            or not all(c in LEAGUES for c in comps)):
        raise ValueError("API-Football competitions must be known codes")
    budget = config.get("daily_budget", 90)
    if type(budget) is not int or not 10 <= budget <= 7500:
        raise ValueError("API-Football daily budget out of range")
    season = config.get("season")
    if season is not None and (type(season) is not int or not 2000 <= season <= 2100):
        raise ValueError("Invalid API-Football season")
    if type(config.get("odds", True)) is not bool:
        raise ValueError("API-Football odds flag must be boolean")
    return comps, budget, season, config.get("odds", True)


def token_ok(token):
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9]{16,128}", token) is not None


def season_for(now, override=None):
    if override is not None:
        return override
    local = now.astimezone(ROME)
    return local.year if local.month >= 7 else local.year - 1


def errors_of(payload):
    errors = payload.get("errors")
    if not errors:
        return []
    if isinstance(errors, dict):
        return sorted(str(k)[:40] for k in errors)
    return ["error"]


class Client:
    """Budgeted, spaced calls; every raw answer goes into one archive bundle."""

    def __init__(self, state, budget, token, clock, fetch, sleep):
        self.state, self.budget, self.token = state, budget, token
        self.clock, self.fetch, self.sleep = clock, fetch, sleep
        self.bundle, self.calls, self.stop = [], 0, None

    def call(self, path, params):
        if self.stop:
            raise ApiError([self.stop])
        now = self.clock()
        day = now.date().isoformat()
        if self.state.get("day") != day:
            self.state.update(day=day, used=0)
        if self.state["used"] >= self.budget:
            self.stop = "budget"
            raise ApiError(["budget"])
        if self.calls:
            self.sleep(SPACING)
        self.state["used"] += 1  # Counted before the call: a failed call still spends quota.
        self.calls += 1
        url = f"{HOST}{path}?{urlencode(params)}"
        raw = self.fetch(url, self.token)
        observed = self.clock()
        digest = hashlib.sha256(raw).hexdigest()
        self.bundle.append({"path": path, "params": params, "observed_at": observed.isoformat(),
                            "sha256": digest, "body": raw.decode("utf-8")})
        payload = json.loads(raw)
        keys = errors_of(payload)
        if keys:
            if {"requests", "token", "rateLimit", "access"} & set(keys):
                self.stop = keys[0]
            raise ApiError(keys)
        if type(payload.get("response")) is not list:
            raise ValueError("Malformed API-Football response")
        return payload, digest, observed


def archive(folder, bundle, raw=RAW):
    if not bundle:
        return None
    data = gzip.compress(json.dumps(bundle, sort_keys=True).encode(), mtime=0)
    digest = hashlib.sha256(data).hexdigest()
    store = folder / raw
    store.mkdir(mode=0o700, exist_ok=True)
    root_dir(store)
    target = store / (digest + ".gz")
    if not target.exists():
        write(store, target.name, data)
    return digest


def api_fixture(item):
    fx, league, teams = item["fixture"], item["league"], item["teams"]
    values = (fx["id"], league["id"], teams["home"]["id"], teams["away"]["id"])
    if not all(type(v) is int and v > 0 for v in values) or values[2] == values[3]:
        raise ValueError("Invalid API-Football fixture")
    return {"id": fx["id"], "league": league["id"], "kickoff": stamp(fx["date"]),
            "home": str(values[2]), "away": str(values[3]), "status": str(fx["status"]["short"])}


def known_matches(folder, extra=()):
    """Football-Data.org matches with kickoff and club ids: stored results plus the current calendar."""
    out = {}
    path = folder / "shadow.sqlite3"
    if path.exists():
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1)
        try:
            for (body,) in db.execute("SELECT body FROM evidence WHERE kind='result' AND provider='football-data-org'"):
                r = json.loads(body)
                out[r["match_id"]] = {k: r[k] for k in ("match_id", "competition", "home", "away", "kickoff")}
        except sqlite3.Error:
            pass
        finally:
            db.close()
    for f in extra:
        out[f["match_id"]] = {k: f[k] for k in ("match_id", "competition", "home", "away", "kickoff")}
    return list(out.values())


def derive(code, fixtures, known):
    """API team id -> Football-Data.org id, from matches sharing competition and kickoff.

    A slot with one candidate on each side votes for both clubs; slots with several
    matches are resolved with clubs already mapped. A mapping needs MIN_VOTES
    unanimous votes and must be one-to-one.
    """
    slots = defaultdict(list)
    for m in known:
        if m["competition"] == code:
            slots[stamp(m["kickoff"])].append(m)
    votes = defaultdict(lambda: defaultdict(int))
    mapping = {}
    for _ in range(4):
        votes.clear()
        for f in fixtures:
            options = slots.get(f["kickoff"], [])
            if len(options) > 1:
                options = [m for m in options
                           if mapping.get(f["home"], m["home"]) == m["home"]
                           and mapping.get(f["away"], m["away"]) == m["away"]]
            if len(options) == 1:
                votes[f["home"]][options[0]["home"]] += 1
                votes[f["away"]][options[0]["away"]] += 1
        found = {}
        for team, choice in votes.items():
            if len(choice) == 1:
                (fd_id, count), = choice.items()
                if count >= MIN_VOTES:
                    found[team] = fd_id
        reverse = defaultdict(list)
        for team, fd_id in found.items():
            reverse[fd_id].append(team)
        found = {t: f for t, f in found.items() if len(reverse[f]) == 1}
        if found == mapping:
            break
        mapping = found
    return mapping


def link(fixtures, mapping, calendar):
    """Today's API fixture id for each Football-Data.org match, by mapped clubs and kickoff."""
    out = {}
    for f in fixtures:
        home, away = mapping.get(f["home"]), mapping.get(f["away"])
        if home is None or away is None:
            continue
        hits = [c for c in calendar if c["home"] == home and c["away"] == away
                and abs(stamp(c["kickoff"]) - f["kickoff"]) <= timedelta(minutes=30)]
        if len(hits) == 1:
            out[hits[0]["match_id"]] = f["id"]
    return out


def slug(name):
    text = re.sub(r"[^a-z0-9]+", "", str(name).lower())[:40]
    if not text:
        raise ValueError("Empty bookmaker name")
    return "apif-" + text


def lineup_rows(payload, digest, fixture, reverse, observed):
    rows = []
    for item in payload["response"]:
        team = reverse.get(str(item["team"]["id"]))
        names = [p["player"]["name"] for p in item.get("startXI") or [] if isinstance(p.get("player"), dict)]
        if team not in (fixture["home"], fixture["away"]) or len(names) != 11:
            continue
        formation = item.get("formation") or "?"
        summary = f"Modulo {formation}. Titolari: " + ", ".join(str(n) for n in names)
        rows.append({"provider": PROVIDER, "observed_at": observed.isoformat(), "payload_hash": digest,
                     "source_ref": f"{HOST}/fixtures/lineups", "match_id": fixture["match_id"],
                     "kickoff": fixture["kickoff"], "team": team, "kind": "lineup", "summary": summary[:500]})
    return rows


def absence_rows(payload, digest, by_api, reverse, observed):
    rows = []
    for item in payload["response"]:
        try:
            fixture = by_api.get(item["fixture"]["id"])
            team = reverse.get(str(item["team"]["id"]))
            if fixture is None or team not in (fixture["home"], fixture["away"]):
                continue
            player = item["player"]
            reason = str(player.get("reason") or "")[:120]
            kind = "suspension" if re.search(r"suspend|card|red|yellow", reason, re.I) else "injury"
            doubt = " (in dubbio)" if str(player.get("type", "")).lower().startswith("question") else ""
            row = {"provider": PROVIDER, "observed_at": observed.isoformat(), "payload_hash": digest,
                   "source_ref": f"{HOST}/injuries", "match_id": fixture["match_id"], "kickoff": fixture["kickoff"],
                   "team": team, "kind": kind, "summary": f"{player['name']}: {reason or 'assente'}{doubt}"[:500]}
            if type(player.get("id")) is int:
                row["player"] = f"apif-{player['id']}"
            rows.append(row)
        except (KeyError, TypeError, AttributeError):
            continue
    return rows


def odds_rows(payload, digest, by_api, observed):
    rows = []
    for item in payload["response"]:
        try:
            fixture = by_api.get(item["fixture"]["id"])
            if fixture is None or not observed < stamp(fixture["kickoff"]):
                continue
            for book in item["bookmakers"]:
                name = slug(book["name"])
                for bet in book["bets"]:
                    values = {str(v["value"]): v["odd"] for v in bet["values"]}
                    if bet["name"] == "Match Winner":
                        market, keys = "1X2_FT", ("Home", "Draw", "Away")
                    elif bet["name"] == "Goals Over/Under":
                        market, keys = "OU25_FT", ("Over 2.5", "Under 2.5")
                    else:
                        continue
                    try:
                        prices = [float(values[k]) for k in keys]
                    except (KeyError, TypeError, ValueError):
                        continue
                    if all(bounded_number(p, 1.01, 1000) for p in prices):
                        rows.append({"provider": PROVIDER, "match_id": fixture["match_id"],
                                     "kickoff": fixture["kickoff"], "observed_at": observed.isoformat(),
                                     "payload_hash": digest, "source_ref": f"{HOST}/odds",
                                     "bookmaker": name, "market": market, "decimal": prices})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return rows


def load_state(folder, name=STATE):
    path = folder / name
    if not (path.exists() or path.is_symlink()):
        return {}
    try:
        state = read(path, STATE_LIMIT)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def collect(folder, config, calendar, plan, clock, token, fetch=None, sleep=time.sleep):
    """Return ({"news": [...], "market": [...]}, status). Never raises for provider trouble."""
    comps, budget, season_override, with_odds = validate(config)
    rows = {"news": [], "market": []}
    if not token_ok(token):
        return rows, {"status": "credential_missing"}
    now = clock()
    state = load_state(folder)
    if state.get("backoff_until") and stamp(state["backoff_until"]) > now:
        return rows, {"status": "backoff"}
    day = now.astimezone(ROME).date()
    season = season_for(now, season_override)
    today = [f for f in calendar if f["competition"] in comps and f["status"] == "SCHEDULED"
             and stamp(f["kickoff"]).astimezone(ROME).date() == day and now < stamp(f["kickoff"])]
    by_mid = {f["match_id"]: f for f in today}
    if state.get("fixtures_day") != day.isoformat():
        state.update(fixtures_day=day.isoformat(), fixtures={}, lineup_tries={}, odds_done=[], leagues_done=[])
    client = Client(state, budget, token, clock, fetch or get, sleep)
    teams = state.setdefault("teams", {})
    errors, counts = set(), defaultdict(int)
    morning = plan.get("morning_day") is not None or plan.get("label") == "manual"
    wanted = set(plan.get("prematch", [])) & set(by_mid)
    leagues = sorted({by_mid[m]["competition"] for m in (by_mid if morning else wanted)})

    def by_api():
        return {api: by_mid[mid] for mid, api in state["fixtures"].items() if mid in by_mid}

    try:
        for code in leagues:
            if code in state["leagues_done"]:
                continue
            league = LEAGUES[code]
            payload, digest, observed = client.call("/fixtures", {"league": league, "season": season,
                                                                  "date": day.isoformat(), "timezone": "UTC"})
            listed = []
            for item in payload["response"]:
                try:
                    listed.append(api_fixture(item))
                except (KeyError, TypeError, ValueError, AttributeError):
                    counts["rejected_fixtures"] += 1
            mapping = teams.get(code, {}).get("map", {})
            fresh = teams.get(code, {}).get("at")
            unmapped = any(f["home"] not in mapping or f["away"] not in mapping for f in listed)
            if unmapped and (fresh is None or now - stamp(fresh) > timedelta(hours=20)) or (
                    fresh is not None and now - stamp(fresh) > TEAM_REFRESH):
                season_payload, _, _ = client.call("/fixtures", {"league": league, "season": season})
                season_list = []
                for item in season_payload["response"]:
                    try:
                        season_list.append(api_fixture(item))
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue
                mapping = derive(code, season_list, known_matches(folder, today))
                teams[code] = {"map": mapping, "at": now.isoformat()}
            state["fixtures"].update(link(listed, mapping, [f for f in today if f["competition"] == code]))
            state["leagues_done"].append(code)
        lookup = by_api()
        reverse = {api: fd_id for code in teams for api, fd_id in teams[code].get("map", {}).items()}
        if morning:
            for code in leagues:
                league = LEAGUES[code]
                payload, digest, observed = client.call("/injuries", {"league": league, "season": season,
                                                                      "date": day.isoformat()})
                found = absence_rows(payload, digest, lookup, reverse, observed)
                rows["news"].extend(found)
                counts["absences"] += len(found)
                if with_odds:
                    page, pages = 1, 1
                    while page <= min(pages, 3):
                        payload, digest, observed = client.call("/odds", {"league": league, "season": season,
                                                                          "date": day.isoformat(), "page": page})
                        found = odds_rows(payload, digest, lookup, observed)
                        rows["market"].extend(found)
                        counts["quotes"] += len(found)
                        pages = payload.get("paging", {}).get("total", 1) if isinstance(payload.get("paging"), dict) else 1
                        page += 1
        for mid in sorted(wanted, key=lambda m: (by_mid[m]["kickoff"], m)):
            api = state["fixtures"].get(mid)
            fixture = by_mid[mid]
            if api is None:
                counts["unlinked"] += 1
                continue
            tries = state["lineup_tries"].get(mid, 0)
            have = False
            if tries < LINEUP_TRIES:
                payload, digest, observed = client.call("/fixtures/lineups", {"fixture": api})
                state["lineup_tries"][mid] = tries + 1
                found = lineup_rows(payload, digest, fixture, reverse, observed)
                rows["news"].extend(found)
                counts["lineups"] += len(found)
                have = len(found) == 2
            late = stamp(fixture["kickoff"]) - clock() <= LINEUP_FALLBACK
            if with_odds and mid not in state["odds_done"] and (have or late or tries + 1 >= LINEUP_TRIES):
                payload, digest, observed = client.call("/odds", {"fixture": api})
                found = odds_rows(payload, digest, {api: fixture}, observed)
                rows["market"].extend(found)
                counts["quotes"] += len(found)
                state["odds_done"].append(mid)
    except ApiError as exc:
        errors.update(exc.keys)
    except HTTPError as exc:
        errors.add(f"http_{exc.code}")
        if exc.code in (401, 403, 429) or 500 <= exc.code <= 599:
            state["backoff_until"] = retry_deadline(exc, clock()).isoformat()
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        errors.add("invalid_or_unavailable")
    digest = archive(folder, client.bundle)
    write(folder, STATE, (j(state) + "\n").encode())
    status = "ok" if not errors else "partial" if client.calls > 1 else "api_error"
    return rows, {"status": status, "calls": client.calls, "used_today": state.get("used", 0),
                  "budget": budget, "errors": sorted(errors), "linked_fixtures": len(state["fixtures"]),
                  "archive_sha256": digest, **counts}
