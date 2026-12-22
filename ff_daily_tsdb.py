"""TheSportsDB: calendar and results of the Supercoppa Italiana (owner 2026-12-23).

Bzzoiro and Football-Data.org's free plan do not list it. One documented, keyless endpoint
(the public free key 123, 30 requests a minute): /eventsday.php?d=<day>&l=<league>. Reading by day
does not depend on how the provider labels a season that is played in December or in January.
No odds: the forecast is the cup profile (ff_daily_cup.py), without home advantage on neutral ground.

An optional source: any trouble is reported in the health file and never stops the cycle.
Answers with matches are archived in one bundle under raw-tsdb/; empty days are only hashed.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, Request

from ff_daily import j, stamp
from ff_daily_apifootball import ROME, archive, load_state
from ff_daily_bsd import ESTIMATED_DURATION, season_of
from ff_daily_fd import NoRedirect, retry_deadline, write

HOST = "https://www.thesportsdb.com"
BASE = "/api/v1/json/123"  # Public free key, printed in the provider's documentation: not a secret.
PROVIDER = "thesportsdb"
STATE = "tsdb-state.json"
RAW = "raw-tsdb"
LIMIT = 1_000_000
LEAGUES = {"SCI": 4507}
DAYS = (-2, -1, 0, 1)  # Rome days read by the morning and night runs.
SPACING = 2.1
# TheSportsDB club ids of the 2026-27 Serie A -> Football-Data.org ids. Another club keeps a
# tsdb- id: its league form is then unknown and the profile reads it as "other".
CLUBS = {"133667": "fd-98", "134782": "fd-102", "134781": "fd-103", "134783": "fd-104", "134243": "fd-7397",
         "133674": "fd-99", "133818": "fd-470", "133675": "fd-107", "133681": "fd-108", "133676": "fd-109",
         "133668": "fd-110", "133678": "fd-5890", "134270": "fd-5911", "133670": "fd-113", "135728": "fd-112",
         "133682": "fd-100", "133701": "fd-471", "133687": "fd-586", "133679": "fd-115", "134234": "fd-454"}
# Home advantage only for a club at its own ground; every other venue is neutral.
GROUNDS = {"fd-98": ("meazza", "san siro"), "fd-108": ("meazza", "san siro"), "fd-100": ("olimpico",),
           "fd-110": ("olimpico",), "fd-109": ("allianz stadium", "juventus stadium"), "fd-113": ("maradona",)}
OPEN = {"NS", "TBD"}
# Score after 90 minutes: penalties keep it. After extra time (AET) it is unknown, so no result.
FINAL = {"FT", "PEN"}


def get(url):
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "FootballFirstResearch/1.0"})
    with build_opener(NoRedirect()).open(request, timeout=15) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("TheSportsDB response limit")
    return data


def validate(config):
    if not isinstance(config, dict) or set(config) != {"cups"}:
        raise ValueError("Invalid TheSportsDB configuration")
    cups = config["cups"]
    if type(cups) is not list or not cups or len(set(cups)) != len(cups) or not all(c in LEAGUES for c in cups):
        raise ValueError("TheSportsDB cups must be known codes")
    return cups


def neutral(home, venue, country):
    if country != "Italy":
        return True
    return not any(name in str(venue or "").lower() for name in GROUNDS.get(home, ()))


def event_row(item, code, digest, observed):
    """("fixture" | "result" | None, row) of one event; raises on a malformed one."""
    if str(item["idLeague"]) != str(LEAGUES[code]):
        raise ValueError("Another league")
    event, home, away = (str(item[k]) for k in ("idEvent", "idHomeTeam", "idAwayTeam"))
    if not all(v.isascii() and v.isdigit() for v in (event, home, away)) or home == away:
        raise ValueError("Invalid TheSportsDB event")
    kickoff = datetime.fromisoformat(item["strTimestamp"])  # UTC, without an offset.
    kickoff = kickoff.replace(tzinfo=timezone.utc) if kickoff.tzinfo is None else kickoff
    home, away = (CLUBS.get(v, f"tsdb-{v}") for v in (home, away))
    row = {"provider": PROVIDER, "observed_at": observed.isoformat(), "payload_hash": digest,
           "source_ref": f"{HOST}/event/{event}", "competition": code, "season": season_of(kickoff),
           "match_id": f"tsdb-{event}", "home": home, "away": away, "kickoff": kickoff.isoformat(),
           "neutral": neutral(home, item.get("strVenue"), item.get("strCountry"))}
    status = str(item.get("strStatus") or "NS").upper()
    if str(item.get("strPostponed") or "").lower() == "yes" or status == "PST":
        return "fixture", {**row, "status": "POSTPONED"}
    if status == "CANC":
        return "fixture", {**row, "status": "CANCELLED"}
    if status in OPEN:
        return "fixture", {**row, "status": "SCHEDULED"}
    if status in FINAL:
        score = [int(item["intHomeScore"]), int(item["intAwayScore"])]
        final = min(kickoff + ESTIMATED_DURATION, observed)
        if final > kickoff:
            return "result", {**row, "status": "FINISHED", "actual_kickoff": row["kickoff"], "score": score,
                              "final_at": final.isoformat(), "timing": "scheduled_estimate"}
    return None, row


def collect(folder, config, clock, plan=None, fetch=None, sleep=time.sleep):
    """({"fixture", "result", "coverage"}, status); never raises for provider trouble."""
    cups = validate(config)
    rows = {"fixture": [], "result": [], "coverage": []}
    now = clock()
    today = now.astimezone(ROME).date()
    state = load_state(folder, STATE)
    if state.get("backoff_until") and stamp(state["backoff_until"]) > now:
        return rows, {"status": "backoff"}
    label = str((plan or {}).get("label") or "manual")
    if label == "prematch" and not any(str(m).startswith("tsdb-") for m in plan.get("prematch") or []):
        # Nothing of ours is due: no call, this morning's scan stays the coverage.
        rows["coverage"] = [r for c, r in (state.get("coverage") or {}).items()
                            if c in cups and r.get("day") == today.isoformat()]
        return rows, {"status": "ok", "calls": 0}
    errors, bundle, calls = set(), [], 0
    try:
        for code in cups:
            found, names, rejected, report = {}, {}, 0, None
            for shift in DAYS:
                if calls:
                    sleep(SPACING)
                calls += 1
                params = {"d": (today + timedelta(days=shift)).isoformat(), "l": LEAGUES[code]}
                raw = (fetch or get)(f"{HOST}{BASE}/eventsday.php?{urlencode(params)}")
                observed, digest = clock(), hashlib.sha256(raw).hexdigest()
                payload = json.loads(raw)
                if not isinstance(payload, dict) or "events" not in payload:
                    raise ValueError("Malformed TheSportsDB answer")
                items = payload["events"] or []
                if type(items) is not list:
                    raise ValueError("Malformed TheSportsDB answer")
                if items:
                    bundle.append({"path": "/eventsday.php", "params": params, "observed_at": observed.isoformat(),
                                   "sha256": digest, "body": raw.decode("utf-8")})
                for item in items:
                    try:
                        kind, row = event_row(item, code, digest, observed)
                    except (KeyError, TypeError, ValueError, AttributeError):
                        rejected += 1
                        continue
                    if kind:
                        found[row["match_id"]] = (kind, row)  # A match listed on two days counts once.
                    for side in ("Home", "Away"):
                        club, name = row[side.lower()], item.get(f"str{side}Team")
                        if club.startswith("tsdb-") and isinstance(name, str) and name.strip():
                            names[club] = name.strip()[:60]
                if shift == 0:
                    report = {"provider": PROVIDER, "observed_at": observed.isoformat(), "payload_hash": digest,
                              "competition": code, "day": today.isoformat(), "source_ref": f"{HOST}{BASE}/eventsday.php"}
            report["status"] = "PARTIAL" if rejected else "COMPLETE"
            for kind, row in found.values():
                rows[kind].append(row)
            rows["coverage"].append(report)
            state.setdefault("coverage", {})[code] = report
            state.setdefault("names", {}).update(names)
            state["cup_calendar"] = [f for f in state.get("cup_calendar", []) if f["competition"] != code] + [
                {k: r[k] for k in ("match_id", "competition", "home", "away", "kickoff", "status")}
                for kind, r in found.values() if kind == "fixture"]
        state.pop("backoff_until", None)
    except HTTPError as exc:
        errors.add(f"http_{exc.code}")
        if exc.code in (401, 403, 429) or 500 <= exc.code <= 599:
            state["backoff_until"] = retry_deadline(exc, clock()).isoformat()
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        errors.add("invalid_or_unavailable")
    digest = archive(folder, bundle, RAW)
    write(folder, STATE, (j(state) + "\n").encode())
    return rows, {"status": "api_error" if errors else "ok", "calls": calls, "fixtures": len(rows["fixture"]),
                  "results": len(rows["result"]), "errors": sorted(errors), "archive_sha256": digest}
