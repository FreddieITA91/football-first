"""Private football-data.co.uk pre-match 1X2 odds, keyless, with reviewed team aliases.

The public fixtures.csv carries bookmaker prices for the coming round. Each fetch is
archived by SHA-256, and only rows that map to exactly one scheduled fixture
(reviewed alias for both teams, kickoff within 30 minutes) become market rows.
"""
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
from urllib.error import HTTPError
from urllib.request import build_opener, Request
from zoneinfo import ZoneInfo
from ff_daily import bounded_number, file_mode, identifier, j, read, root_dir, stamp
from ff_daily_fd import NoRedirect, retry_deadline, write

PROVIDER = "football-data-co-uk"
URL = "https://football-data.co.uk/fixtures.csv"
LIMIT = 2_000_000
STATE = "fdcouk-state.json"
RAW = "raw-fdcouk"
REFRESH = timedelta(hours=3)
# The site republishes the file before each round. Unchanged bytes seen for longer
# than this are an abandoned file, not a current quote (re-fetching is not re-observing).
MAX_UNCHANGED = timedelta(days=4)
LONDON, ROME = ZoneInfo("Europe/London"), ZoneInfo("Europe/Rome")
# Individual books only: Max/Avg columns are aggregates, not independent quotes.
BOOKS = ("B365", "BFD", "BV", "BW", "PP", "SKB", "BFE")
TOTAL_BOOKS = ("B365", "BFE")  # The only individual books with over/under 2.5 prices.
DIVISIONS = {"SA": "I1", "PL": "E0", "BL1": "D1", "DED": "N1", "PD": "SP1", "FL1": "F1",
             "PPL": "P1", "ELC": "E1", "SB": "I2"}


def get(url):
    with build_opener(NoRedirect()).open(Request(url, headers={"Accept": "text/csv",
                       "User-Agent": "FootballFirstResearch/1.0"}), timeout=20) as response:
        return response.read(LIMIT + 1)


def validate(config):
    comps, aliases = config.get("competitions"), config.get("team_aliases")
    if (type(comps) is not list or not 1 <= len(comps) <= len(DIVISIONS) or len(set(comps)) != len(comps)
            or not set(comps) <= set(DIVISIONS) or type(aliases) is not dict):
        raise ValueError("Invalid football-data.co.uk odds configuration")
    for code in comps:
        table = aliases.get(code)
        if type(table) is not dict or not 2 <= len(table) <= 40:
            raise ValueError("Missing reviewed aliases")
        values = list(table.values())
        if len(set(values)) != len(values):
            raise ValueError("Two names map to one team")
        for name, value in table.items():
            if not isinstance(name, str) or not 1 <= len(name) <= 60:
                raise ValueError("Invalid alias name")
            identifier(value)
    return comps, aliases


def kickoff(row):
    local = datetime.strptime(row["Date"] + " " + row["Time"], "%d/%m/%Y %H:%M")
    return local.replace(tzinfo=LONDON).astimezone(timezone.utc)


def decode(raw, comps, aliases, fixtures, observed):
    digest = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig")
    division = {DIVISIONS[c]: c for c in comps}
    rows, claimed, clash = [], {}, set()
    for line in csv.DictReader(io.StringIO(text)):
        try:
            if None in line or None in line.values():
                continue  # Field count differs from the header: columns may be shifted.
            code = division.get(line["Div"])
            if code is None:
                continue
            table = aliases[code]
            home, away, at = table.get(line["HomeTeam"]), table.get(line["AwayTeam"]), kickoff(line)
            if home is None or away is None or observed >= at:
                continue
            match = [f for f in fixtures if f["competition"] == code and f["home"] == home and f["away"] == away
                     and abs(stamp(f["kickoff"]) - at) <= timedelta(minutes=30)]
            if len(match) != 1:
                continue
            fixture = match[0]
            mid = fixture["match_id"]
            if mid in claimed:
                clash.add(mid)
                continue
            quotes = []
            for book in BOOKS:
                prices = [line.get(book + side) for side in "HDA"]
                try:
                    prices = [float(p) for p in prices]
                except (TypeError, ValueError):
                    continue
                if all(bounded_number(p, 1.01, 1000) for p in prices):
                    quotes.append({"provider": PROVIDER, "match_id": mid, "kickoff": fixture["kickoff"],
                                   "observed_at": observed.isoformat(), "payload_hash": digest,
                                   "source_ref": URL, "bookmaker": book.lower(), "market": "1X2_FT",
                                   "decimal": prices})
            for book in TOTAL_BOOKS:
                try:
                    prices = [float(line[book + ">2.5"]), float(line[book + "<2.5"])]
                except (KeyError, TypeError, ValueError):
                    continue
                if all(bounded_number(p, 1.01, 1000) for p in prices):
                    quotes.append({"provider": PROVIDER, "match_id": mid, "kickoff": fixture["kickoff"],
                                   "observed_at": observed.isoformat(), "payload_hash": digest,
                                   "source_ref": URL, "bookmaker": book.lower(), "market": "OU25_FT",
                                   "decimal": prices})
            claimed[mid] = quotes
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
            continue
    for mid, quotes in claimed.items():
        if mid not in clash:
            rows.extend(quotes)
    return rows, digest


def collect(folder, config, fixtures, clock, fetch=None):
    comps, aliases = validate(config)
    fetch = fetch or get
    now = clock()
    path = folder / STATE
    state = read(path, 100000) if path.exists() or path.is_symlink() else {}
    if state.get("backoff_until") and stamp(state["backoff_until"]) > now:
        return [], {"status": "backoff"}
    day = now.astimezone(ROME).date()
    eligible = [f for f in fixtures if f["competition"] in comps and f["status"] == "SCHEDULED"
                and stamp(f["kickoff"]).astimezone(ROME).date() == day
                and now < stamp(f["kickoff"]) <= now + timedelta(hours=16)]
    if not eligible:
        return [], {"status": "ok", "quotes": 0, "fetched": False}
    last = state.get("fetched_at")
    if last and stamp(last) > now:
        raise ValueError("Clock rollback in football-data.co.uk state")
    if last and now - stamp(last) < REFRESH:
        return [], {"status": "ok", "quotes": 0, "fetched": False}
    previous = {k: state[k] for k in ("digest", "first_seen") if k in state}
    state = {"fetched_at": now.isoformat(), **previous}
    write(folder, path.name, j(state).encode())  # Record before the call: at most one try per window.
    raw_dir = folder / RAW
    raw_dir.mkdir(mode=0o700, exist_ok=True)
    root_dir(raw_dir)
    try:
        raw = fetch(URL)
        observed = clock()
        if len(raw) > LIMIT:
            raise ValueError("Odds file too large")
        rows, digest = decode(raw, comps, aliases, eligible, observed)
        if previous.get("digest") != digest:
            state.update(digest=digest, first_seen=observed.isoformat())
            write(folder, path.name, j(state).encode())
        unchanged = observed - stamp(state["first_seen"])
        if unchanged > MAX_UNCHANGED:
            rows = []
        target = raw_dir / (digest + ".csv")
        if target.exists() or target.is_symlink():
            file_mode(target)
            with target.open("rb") as stream:
                if hashlib.sha256(stream.read(LIMIT + 1)).hexdigest() != digest:
                    raise ValueError("Archived odds changed")
        else:
            write(raw_dir, target.name, raw)
    except HTTPError as exc:
        if exc.code in (403, 429) or 500 <= exc.code <= 599:
            state["backoff_until"] = retry_deadline(exc, clock()).isoformat()
            write(folder, path.name, j(state).encode())
        return [], {"status": "http_error", "code": exc.code}
    matched = len({r["match_id"] for r in rows})
    return rows, {"status": "stale_file" if unchanged > MAX_UNCHANGED else "ok", "fetched": True,
                  "quotes": len(rows), "matched_fixtures": matched, "eligible_fixtures": len(eligible),
                  "file_unchanged_hours": round(unchanged.total_seconds() / 3600, 1)}


# Season result files: a second, independent origin for results plus post-match
# tactical data (xG, shots, corners). Matched only to Football-Data.org results
# already in the store, by reviewed aliases and kickoff within 30 minutes.
SEASON_URL = "https://football-data.co.uk/mmz4281/{season}/{division}.csv"
RESULT_STATE = "fdcouk-results.json"
RESULT_REFRESH = timedelta(hours=24)
ESTIMATED_DURATION = timedelta(minutes=115)  # Same declared estimate as Football-Data.org.


def season_code(now):
    year = now.year if now.month >= 7 else now.year - 1
    return f"{year % 100:02d}{(year + 1) % 100:02d}"


def season_days(now):
    """Days since 1 July of the running season: the span one season file covers."""
    year = now.year if now.month >= 7 else now.year - 1
    return (now - datetime(year, 7, 1, tzinfo=timezone.utc)).days + 1


def pair(line, home, away, kind=float):
    values = [kind(line[home]), kind(line[away])]
    return values


def decode_results(raw, code, aliases, known, observed, url):
    """Finished rows -> result and tactical evidence on the matching known match."""
    digest = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig")
    table = aliases[code]
    division = DIVISIONS[code]
    found, twice = {}, set()
    for line in csv.DictReader(io.StringIO(text)):
        try:
            if None in line or None in line.values() or line["Div"] != division:
                continue
            if line.get("FTHG", "") == "" or line.get("FTAG", "") == "":
                continue
            home, away, at = table.get(line["HomeTeam"]), table.get(line["AwayTeam"]), kickoff(line)
            if home is None or away is None:
                continue
            match = [k for k in known if k["competition"] == code and k["home"] == home and k["away"] == away
                     and abs(stamp(k["kickoff"]) - at) <= timedelta(minutes=30)]
            if len(match) != 1:
                continue
            ref = match[0]
            mid = ref["match_id"]
            if mid in found:
                twice.add(mid)
                continue
            score = pair(line, "FTHG", "FTAG", int)
            if not all(0 <= v <= 40 for v in score):
                continue
            start = stamp(ref["kickoff"])
            final = min(start + ESTIMATED_DURATION, observed)
            if final <= start:
                continue
            base = {"provider": PROVIDER, "observed_at": observed.isoformat(), "payload_hash": digest,
                    "source_ref": url, "competition": code, "season": ref["season"], "match_id": mid,
                    "home": home, "away": away, "kickoff": ref["kickoff"], "final_at": final.isoformat()}
            result = {**base, "status": "FINISHED", "actual_kickoff": ref["kickoff"], "score": score,
                      "timing": "scheduled_estimate"}
            metrics = {}
            for name, (h, a), limit in (("xg", ("HxG", "AxG"), 20), ("shots", ("HS", "AS"), 500),
                                        ("shots_on_target", ("HST", "AST"), 500), ("corners", ("HC", "AC"), 500),
                                        ("fouls", ("HF", "AF"), 500)):
                try:
                    values = pair(line, h, a)
                except (KeyError, TypeError, ValueError):
                    continue
                if all(bounded_number(v, 0, limit) for v in values):
                    metrics[name] = values
            try:
                # Cards shown per side: a yellow and a red each count one.
                cards = [a + b for a, b in zip(pair(line, "HY", "AY", int), pair(line, "HR", "AR", int))]
                if all(0 <= v <= 30 for v in cards):
                    metrics["cards"] = cards
            except (KeyError, TypeError, ValueError):
                pass
            found[mid] = (result, {**base, "metrics": metrics} if metrics else None)
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
            continue
    results, tactical = [], []
    for mid, (result, extra) in found.items():
        if mid in twice:
            continue  # Listed twice: the copies may disagree, keep neither.
        results.append(result)
        if extra:
            tactical.append(extra)
    return results, tactical, digest


def collect_results(folder, config, known, clock, fetch=None):
    comps, aliases = validate(config)
    fetch = fetch or get
    now = clock()
    path = folder / RESULT_STATE
    try:
        state = read(path, 100000) if path.exists() or path.is_symlink() else {}
        done = state.get("fetched", {})
        if not isinstance(done, dict):
            raise ValueError("Invalid state")
        for v in done.values():
            stamp(v)
    except (OSError, ValueError, TypeError, AttributeError):
        state, done = {}, {}  # Corrupt bookkeeping only costs one extra download.
    backoff = state.get("backoff_until")
    if isinstance(backoff, str) and stamp(backoff) > now:
        return [], [], {"status": "backoff"}
    raw_dir = folder / RAW
    raw_dir.mkdir(mode=0o700, exist_ok=True)
    root_dir(raw_dir)
    results, tactical, failed, fetched = [], [], [], []
    for code in comps:
        pending = [k for k in known if k["competition"] == code]
        if not pending:
            continue
        last = done.get(code)
        if last and now - stamp(last) < RESULT_REFRESH and stamp(last) <= now:
            continue
        done[code] = now.isoformat()
        write(folder, path.name, j({"fetched": done}).encode())  # Before the call: one try per day.
        url = SEASON_URL.format(season=season_code(now), division=DIVISIONS[code])
        try:
            raw = fetch(url)
            observed = clock()
            if len(raw) > LIMIT:
                raise ValueError("Results file too large")
            r, t, digest = decode_results(raw, code, aliases, pending, observed, url)
            target = raw_dir / (digest + ".csv")
            if target.exists() or target.is_symlink():
                file_mode(target)
                with target.open("rb") as stream:
                    if hashlib.sha256(stream.read(LIMIT + 1)).hexdigest() != digest:
                        raise ValueError("Archived results changed")
            else:
                write(raw_dir, target.name, raw)
            results.extend(r)
            tactical.extend(t)
            fetched.append(code)
        except HTTPError as exc:
            failed.append(code)
            if exc.code == 429 or 500 <= exc.code <= 599:
                write(folder, path.name, j({"fetched": done, "backoff_until":
                                            retry_deadline(exc, clock()).isoformat()}).encode())
                break
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            failed.append(code)
    return results, tactical, {"status": "partial" if failed else "ok", "fetched": fetched,
                               "failed": failed, "results": len(results), "tactical": len(tactical)}
