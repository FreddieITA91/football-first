"""Private daily shadow cycle over authorized, normalized source snapshots."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import ff_daily_markets
import ff_daily_page
from ff_daily_model import COMPETITIONS, OUTCOMES, PROFILES, bounded_number, forecast
from ff_data import timestamp

REPO = Path(__file__).resolve().parent
# GitHub-hosted cron runs are often hours apart; a forecast is issued once,
# at the first cycle within this window before the scheduled kickoff.
PREMATCH_WINDOW = timedelta(hours=36)  # Today and tomorrow (Rome); see docs.
REVISION_WINDOW = timedelta(hours=12)  # An earlier forecast is revised once inside this window.
# Scheduled mode (ff_daily_schedule): issue at 08:00 Rome, revise once shortly before kickoff.
PREMATCH_LEAD = timedelta(minutes=55)  # Window in which a forecast is revised before kickoff.
LINEUP_FALLBACK = timedelta(minutes=25)  # Without lineups by then, revise anyway on odds and absences.
ODDS_SHIFT = 0.03  # De-margined probability change reported as an odds drop or rise.
SCHEMA = """
CREATE TABLE IF NOT EXISTS forecasts(id TEXT PRIMARY KEY, kickoff TEXT NOT NULL, issued TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence(kind TEXT NOT NULL, id TEXT NOT NULL, provider TEXT NOT NULL,
 observed TEXT NOT NULL, digest TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(kind,id,provider,observed,digest));
CREATE TABLE IF NOT EXISTS strategy(at TEXT PRIMARY KEY, profile TEXT NOT NULL, decision TEXT NOT NULL);
"""


def stamp(value):
    return timestamp(value).astimezone(timezone.utc)


def j(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value):
        raise ValueError("Invalid identifier")
    return value


def file_mode(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077 or s.st_uid != os.getuid():
        raise ValueError("Expected owner-only file")


def root_dir(folder):
    path = Path(folder)
    if not path.is_absolute() or path.is_symlink() or path.resolve(strict=True) != path:
        raise ValueError("Explicit canonical state directory required")
    s = path.stat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError("Expected owner-only state directory")
    if path == REPO or path in REPO.parents or REPO in path.parents:
        raise ValueError("State must be outside repository")
    return path


def not_finite(_):
    raise ValueError("Nonfinite JSON")


def read(path, limit):
    file_mode(path)
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Input file too large")
    return json.loads(raw, parse_constant=not_finite)


def policy(value):
    if value.get("mode") != "shadow_only" or type(value.get("sources")) is not list:
        raise ValueError("Explicit shadow-only source policy required")
    sources = {}
    for row in value["sources"]:
        name = identifier(row["provider"])
        uses = row["uses"]
        if (name in sources or type(uses) is not list or not uses
                or not set(uses) <= {"fixture", "result", "market", "tactical", "news", "player"}
                or not isinstance(row.get("review_ref"), str) or not row["review_ref"].strip()):
            raise ValueError("Malformed source policy")
        sources[name] = (set(uses), identifier(row["origin_group"]), stamp(row["approved_at"]))
    return sources


def origin_rules(value):
    """Private shadow only: independent result origins needed for history and scoring.

    Both default to two. One is an explicit owner relaxation for sources such as
    Football-Data.org that publish scores but no measured final whistle.
    """
    rules = value.get("result_min_origins", {"history":2, "scoring":2})
    if (type(rules) is not dict or set(rules) != {"history", "scoring"}
            or any(rules[k] not in (1, 2) or type(rules[k]) is not int for k in rules)):
        raise ValueError("result_min_origins needs history and scoring set to 1 or 2")
    return rules


def proof(row, kind, sources, now):
    name = identifier(row["provider"])
    at = stamp(row["observed_at"])
    allowed, _, approved = sources.get(name, (set(), "", now))
    ref = urlsplit(row["source_ref"])
    if (kind not in allowed or not approved <= at <= now or ref.scheme != "https"
            or not ref.hostname or ref.username is not None or ref.query or ref.fragment
            or not isinstance(row.get("payload_hash"), str) or not re.fullmatch(r"[a-f0-9]{64}", row["payload_hash"])):
        raise ValueError("Source or observation not allowed")
    return at


def identity(row):
    return (*(identifier(row[k]) for k in ("competition", "season", "home", "away")), stamp(row["kickoff"]))


def normalize(row, kind, sources, now):
    at = proof(row, "fixture" if kind == "coverage" else kind, sources, now)
    if kind == "coverage":
        identifier(row["competition"])
        datetime.strptime(row["day"], "%Y-%m-%d")
        if row["status"] not in ("COMPLETE", "PARTIAL", "UNAVAILABLE"):
            raise ValueError("Invalid coverage")
    else:
        identifier(row["match_id"])
    if kind in {"fixture", "result", "tactical"}:
        *_, kickoff = identity(row)
        if row["home"] == row["away"]:
            raise ValueError("Duplicate team")
    if kind == "fixture" and row["status"] not in {"SCHEDULED", "POSTPONED", "CANCELLED"}:
        raise ValueError("Fixture status not admitted")
    if kind == "result":
        score = row["score"]
        actual = stamp(row["actual_kickoff"])
        if (row["status"] != "FINISHED" or not actual < stamp(row["final_at"]) <= at
                or type(score) is not list or len(score) != 2 or not all(type(v) is int and 0 <= v <= 40 for v in score)):
            raise ValueError("Result must include regulation score and real final time")
    if kind == "market":
        identifier(row["bookmaker"])
        prices = row["decimal"]
        size = {"1X2_FT": 3, "OU15_FT": 2, "OU25_FT": 2, "OU35_FT": 2, "BTTS_FT": 2,
                **{f"CORNERS{x}_FT": 2 for x in (7.5, 8.5, 9.5, 10.5, 11.5)}}.get(row["market"])
        if size is None and re.fullmatch(r"KEY:[a-z0-9_.\-]{3,40}", str(row["market"])):
            size = 2  # A bookmaker over/under line on an engine market key (ff_daily_bsd.line_rows).
        if (size is None or not at < stamp(row["kickoff"]) or type(prices) is not list
                or len(prices) != size or not all(bounded_number(p, 1.01, 1000) for p in prices)):
            raise ValueError("Malformed or late odds")
    if kind == "tactical":
        fields = {"xg", "shots", "shots_on_target", "corners", "cards", "fouls", "possession_pct", "pressures"}
        metrics = row["metrics"]
        if not kickoff < stamp(row["final_at"]) <= at or type(metrics) is not dict or not metrics or not set(metrics) <= fields:
            raise ValueError("Invalid tactical observation")
        for metric, pair in metrics.items():
            limit = 20 if metric == "xg" else 100 if metric == "possession_pct" else 500
            if type(pair) is not list or len(pair) != 2 or not all(bounded_number(v, 0, limit) for v in pair):
                raise ValueError("Invalid tactical value")
    if kind == "news":
        identifier(row["team"])
        if row.get("player") is not None:
            identifier(row["player"])
        if (row["kind"] not in {"injury", "suspension", "lineup", "rotation", "tactical_note"}
                or not isinstance(row["summary"], str) or not 1 <= len(row["summary"]) <= 500):
            raise ValueError("Invalid team context")
    if kind == "player":
        identifier(row["team"])
        identifier(row["player"])
        start, end = stamp(row["period_start"]), stamp(row["period_end"])
        metrics = row["metrics"]
        limits = {"minutes":10000,"goals":100,"assists":100,"xg":100,"xa":100,
                  "shots":1000,"key_passes":1000,"appearances":100}
        if (not start < end <= at < stamp(row["kickoff"]) or end-start > timedelta(days=366)
                or type(metrics) is not dict or not metrics or not set(metrics) <= limits.keys()
                or not all(bounded_number(n,0,limits[k]) for k,n in metrics.items())):
            raise ValueError("Invalid pre-match player evidence")
    return {**row, "observed_at": at.isoformat()}


def snapshot(value, sources, now):
    generated = stamp(value["generated_at"])
    if not now - timedelta(hours=12) <= generated <= now:
        raise ValueError("Stale or future snapshot")
    types = ("fixture", "coverage", "result", "market", "tactical", "news", "player")
    out, rejects = defaultdict(list), Counter()
    for kind in types:
        rows = value.get(kind, [])
        if type(rows) is not list or len(rows) > 40000:
            raise ValueError("Malformed section")
        for row in rows:
            try:
                out[kind].append(normalize(row, kind, sources, generated))
            except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
                rejects[kind] += 1
    return out, dict(rejects)


def store(db, rows):
    for kind in ("result", "tactical", "market", "player", "news"):
        fresh = rows[kind]
        if kind == "result":
            fresh = [r for r in fresh if not repeated_estimate(db, r)]
        # One payload carries many bookmakers: keep each quote, not just the first.
        db.executemany("INSERT OR IGNORE INTO evidence VALUES (?,?,?,?,?,?)",
                       [(kind, r["match_id"], r["provider"], r["observed_at"],
                         r["payload_hash"] + (":" + r["bookmaker"] if kind == "market" else "")
                         + (":" + r["market"] if kind == "market" and r["market"] != "1X2_FT" else ""), j(r))
                        for r in fresh])


def repeated_estimate(db, row):
    """Do not re-stamp an unchanged estimated-timing result on every poll."""
    if row.get("timing") != "scheduled_estimate":
        return False
    for (body,) in db.execute("SELECT body FROM evidence WHERE kind='result' AND id=? AND provider=?",
                              (row["match_id"], row["provider"])):
        old = json.loads(body)
        if identity(old) == identity(row) and old["score"] == row["score"]:
            return True
    return False


def evidence(db, sources, now, kind, key=None):
    query = "SELECT body FROM evidence WHERE kind=? AND observed<=?"
    args = [kind, now.isoformat()]
    if key is not None:
        query += " AND id=? AND observed>=?"
        args += [key, (now-timedelta(hours=36)).isoformat()]
    for (body,) in db.execute(query+" ORDER BY observed,provider,digest", args):
        row = json.loads(body)
        try:
            proof(row, kind, sources, now)
            yield row
        except ValueError:
            continue


def known_results(db, sources, now, history_min=2):
    buckets, advanced = defaultdict(list), defaultdict(list)
    for row in evidence(db, sources, now, "result"):
        buckets[row["match_id"]].append(row)
    for row in evidence(db, sources, now, "tactical"):
        advanced[row["match_id"]].append(row)
    results, conflicts = {}, set()
    for key, rows in buckets.items():
        signatures = {(identity(r), tuple(r["score"])) for r in rows}
        # Estimated timings carry no measurement to compare; under the strict
        # default every row's timing must agree.
        timed = [r for r in rows if history_min == 2 or r.get("timing") != "scheduled_estimate"] or rows[:1]
        actual_times = [stamp(r["actual_kickoff"]) for r in timed]
        final_times = [stamp(r["final_at"]) for r in timed]
        if (len(signatures) != 1 or max(actual_times)-min(actual_times)>timedelta(seconds=60)
                or max(final_times)-min(final_times)>timedelta(seconds=60)):
            conflicts.add(key)
            continue
        pair = None
        for n, b in enumerate(rows):
            for a in rows[:n]:
                if (sources[a["provider"]][1] != sources[b["provider"]][1]
                        and a["payload_hash"] != b["payload_hash"] and a["source_ref"] != b["source_ref"]):
                    pair = (a, b)
                    break
            if pair:
                break
        if not pair:
            if history_min == 2:
                continue
            pair = (rows[0], rows[0])
        a, b = pair
        end = max(stamp(a["final_at"]), stamp(b["final_at"]))
        by_provider = {}
        for r in advanced[key]:
            if identity(r) == identity(a) and stamp(r["observed_at"]) >= end:
                old = by_provider.get(r["provider"])
                if old and old[0] == r["observed_at"] and old[1] != r["metrics"]:
                    by_provider[r["provider"]] = (r["observed_at"], None)
                elif not old or old[0] != r["observed_at"]:
                    by_provider[r["provider"]] = (r["observed_at"], r["metrics"])
        results[key] = {**a, "final_at":end.isoformat(), "observed_at":b["observed_at"],
                        "actual_kickoff":min(actual_times).isoformat(),
                        "evidence_providers":[a["provider"]] if a is b else [a["provider"],b["provider"]],
                        "independent_origins":len({sources[a["provider"]][1],sources[b["provider"]][1]}),
                        "tactical":[{"provider":p,"observed_at":t,"metrics":m}
                                    for p,(t,m) in by_provider.items() if m]}
    return results, conflicts


# Post-match counts: when sources disagree, the first of these settles (football-data.co.uk is
# what the count models were fitted on; BSD settles until its file arrives, and alone for cups).
STAT_PREFERENCE = ("football-data-co-uk", "bzzoiro-sports-data")


def stat_value(tactical, field):
    """One source's [home, away] for a post-match count: the shared value, else the preferred
    source's (None if that source itself disagrees or no listed source has it)."""
    values = [m for m in tactical if field in m["metrics"]]
    if len({tuple(m["metrics"][field]) for m in values}) == 1:
        return values[0]["metrics"][field]
    for provider in STAT_PREFERENCE:
        mine = {tuple(m["metrics"][field]) for m in values if m.get("provider") == provider}
        if mine:
            return list(mine.pop()) if len(mine) == 1 else None
    return None


def settled_truth(score, tactical):
    """0/1 outcome of every market; post-match counts as stat_value() reads them."""
    counts = {}
    for kind, field in (("corners", "corners"), ("cards", "cards"), ("shots", "shots"), ("sot", "shots_on_target")):
        counts[kind] = stat_value(tactical, field)
    hit = ff_daily_markets.truth(score, counts["corners"], counts["cards"], counts["shots"], counts["sot"])
    s, t = score
    hit.update(home=int(s > t), draw=int(s == t), away=int(t > s))
    return hit


def selection_outcome(extra, score, tactical):
    """Did the chosen market land, and what did a 1-unit play at the found price return?"""
    sel = (extra or {}).get("selection") or {}
    chosen = sel.get("chosen")
    if not chosen:
        return None
    hit = settled_truth(score, tactical)

    def won(key, side):
        return None if key not in hit else bool(hit[key]) == (side == "yes")
    landed = won(chosen["key"], chosen["side"])
    if landed is None:
        return None
    out = {"key": chosen["key"], "side": chosen["side"], "family": chosen["family"], "hit": landed,
           "strong": sel.get("strong", False)}
    price = sel.get("price") or {}
    if price.get("verdict") == "play":
        out["play_return"] = price["odds"] - 1 if landed else -1.0
    alt = price.get("value_alternative")
    if alt and won(alt["key"], alt["side"]) is not None:
        out["alternative_return"] = alt["odds"] - 1 if won(alt["key"], alt["side"]) else -1.0
    return out


def selection_summary(graded):
    """Chosen-market hit rate, overall and on strong reads, and the record of marked plays."""
    rows = [r["selection"] for r in graded if r.get("selection")]
    if not rows:
        return {"settled": 0}
    strong = [r for r in rows if r["strong"]]
    plays = [r["play_return"] for r in rows if "play_return" in r]
    plays += [r["alternative_return"] for r in rows if "alternative_return" in r]
    return {"settled": len(rows), "hits": sum(r["hit"] for r in rows), "strong": len(strong),
            "strong_hits": sum(r["hit"] for r in strong), "plays": len(plays), "play_return": sum(plays)}


def market_losses(extra, score, tactical):
    """Squared error per secondary market; a count is used only when every source agrees."""
    if not extra:
        return {}
    hit = settled_truth(score, tactical)
    probs = dict(extra["goals"])
    for kind in ("corners", "cards", "shots", "sot"):
        if extra.get(kind):
            probs.update(extra[kind]["probabilities"])
    return {k: (probs[k]-v)**2 for k, v in hit.items() if k in probs}


def revision_summary(graded):
    """Early forecast against its revision, on settled matches that had both."""
    pairs = [r for r in graded if r.get("early")]
    if not pairs:
        return {"settled":0}
    return {"settled":len(pairs),
            "early_brier":sum(r["early"]["loss"]["brier"] for r in pairs)/len(pairs),
            "revised_brier":sum(r["losses"][r["applied"]]["brier"] for r in pairs)/len(pairs),
            "pick_changed":sum(r["early"]["pick"]!=r["pick"] for r in pairs),
            "early_hits":sum(r["early"]["pick"]==r["outcome"] for r in pairs),
            "revised_hits":sum(r["pick"]==r["outcome"] for r in pairs)}


def market_summary(graded):
    """Mean Brier per secondary market and per family over settled forecasts."""
    acc = defaultdict(list)
    for r in graded:
        for k, v in r.get("market_losses", {}).items():
            acc[k].append(v)
    family = defaultdict(list)
    for k, v in acc.items():
        family["corners" if "corners" in k else "cards" if "cards" in k else "shots_on_target" if "sot_" in k
               else "shots" if "shots" in k else "goals"].extend(v)
    return {"by_market": {k: {"brier": sum(v)/len(v), "sample": len(v)} for k, v in sorted(acc.items())},
            "by_family": {k: {"brier": sum(v)/len(v), "sample": len(v)} for k, v in sorted(family.items())}}


def evaluate(db, results, conflicts, active, since, now, zone):
    pending, eligible, settled = Counter(), [], []
    for (body,) in db.execute("SELECT body FROM forecasts ORDER BY kickoff,id"):
        p = json.loads(body)
        key = p["match_id"]
        actual = results.get(key)
        if key in conflicts:
            pending["conflict"] += 1
            continue
        if actual is None:
            pending["scheduled" if now < stamp(p["kickoff"]) else "awaiting_verified_result"] += 1
            continue
        if identity(p) != identity(actual) or stamp(p["issued"]) >= min(stamp(actual["kickoff"]),stamp(actual["actual_kickoff"])):
            pending["fixture_changed"] += 1
            continue
        s, t = actual["score"]
        observed = "home" if s > t else "away" if t > s else "draw"
        truth = {"total_ge_3": int(s+t>=3), "both_score": int(s>0 and t>0)}
        def score(prob):
            return {"brier":sum((prob[k]-(k == observed))**2 for k in OUTCOMES),
                    "logloss":-math.log(max(prob[observed],1e-12)),
                    **{k:(prob[k]-v)**2 for k,v in truth.items()}}
        losses = {name:score(prob) for name, prob in p["profiles"].items()}
        entry = {"match_id":key,"kickoff":p["kickoff"],"score":[s,t],"outcome":observed,
                 "applied":p["applied"],"pick":p["pick"],"losses":losses,
                 "market_losses":market_losses(p.get("markets"),(s,t),actual.get("tactical",[])),
                 "selection":selection_outcome(p.get("markets"),(s,t),actual.get("tactical",[]))}
        if p.get("early"):
            e = p["early"]
            entry["early"] = {"issued":e["issued"],"applied":e["applied"],"pick":e["pick"],
                              "loss":score(e["profiles"][e["applied"]])}
        settled.append(entry)
        if stamp(p["issued"]) >= since:
            eligible.append((stamp(p["kickoff"]).astimezone(zone).date(), losses))
    checks = {}
    for challenger in PROFILES:
        if challenger == active:
            continue
        paired = [(d,x[active],x[challenger]) for d,x in eligible if active in x and challenger in x]
        days = sorted({d for d,_,_ in paired})
        cut = days[len(days)//2] if days else now.date()
        windows = [[(a,b) for d,a,b in paired if (d<cut)==early] for early in (True,False)]
        def gains(metric):
            return [sum(a[metric]-b[metric] for a,b in w)/len(w) if w else None for w in windows]
        brier, logloss = gains("brier"), gains("logloss")
        totals, btts = gains("total_ge_3"), gains("both_score")
        n = [len(w) for w in windows]
        enough = min(n)>=30 and len(days)>=8
        ready = enough and min(brier)>=.02 and min(logloss)>=.01 and min(totals+btts)>=-.01
        checks[challenger] = {"matched_per_window":n,"days":len(days),"brier_gain":brier,
                              "logloss_gain":logloss,"over25_brier_gain":totals,"btts_brier_gain":btts,
                              "status":"passes" if ready else "not_better" if enough else "insufficient_sample"}
    passed = [name for name, r in checks.items() if r["status"]=="passes"]
    chosen = max(passed,key=lambda name:min(checks[name]["brier_gain"])) if passed else active
    return settled, dict(pending), checks, chosen


KEEP_MOVE = 0.02  # See keep_morning_pick().
# Version of the probability method, stored in each forecast. A pre-match revision keeps the morning
# pick only when both were made by the same method: a morning forecast from the decile tables (before
# 2026-12-14) carries their probabilities, alternatives and "plays", and its move against the
# revision would mix the method change with the price move.
METHOD = "price-2026-12-14"


def side_probability(body, key, side):
    """Raw probability of one market side in a stored forecast (1X2 from the price when there is one)."""
    profiles, markets = body.get("profiles") or {}, body.get("markets") or {}
    p = None
    if key in OUTCOMES:
        prof = next((profiles[n] for n in ("market_only", "market") if n in profiles), profiles.get(body.get("applied")))
        p = (prof or {}).get(key)
    else:
        p = (markets.get("goals") or {}).get(key)
        for kind in ("corners", "cards", "shots", "sot"):
            if p is None and isinstance(markets.get(kind), dict):
                p = markets[kind].get("probabilities", {}).get(key)
    if p is None:
        return None
    return p if side == "yes" else 1 - p


def keep_morning_pick(early, revised):
    """The pre-match revision keeps the morning pick unless its price moved against it by more than
    KEEP_MOVE (owner 2026-12-13). Ten-season replay, 2017-22 / 2022-27: picks whose price moved
    against them hit 66.1% / 67.2% (re-chosen at the close: 69.1% / 71.6%); with the price for them
    75.1% / 76.3% (re-chosen: 73.3% / 73.4%). Mixed rule: hit 71.1% -> 71.5%, 72.4% -> 73.1%."""
    before = ((early.get("markets") or {}).get("selection") or {}).get("chosen")
    after = ((revised.get("markets") or {}).get("selection") or {}).get("chosen")
    if not before or not after or (before["key"], before["side"]) == (after["key"], after["side"]):
        return None
    if not early["markets"]["selection"].get("playable") and revised["markets"]["selection"].get("playable"):
        return None  # Under the threshold or too obvious in the morning (or older rule): not worth keeping.
    if early.get("method") != revised.get("method"):
        return None  # Different probability method (see METHOD): the revision's pick stands.
    p0 = side_probability(early, before["key"], before["side"])
    p1 = side_probability(revised, before["key"], before["side"])
    if p0 is None or p1 is None or p1 - p0 < -KEEP_MOVE:
        return None  # Moved against the morning pick (or unknown): the revision's pick stands.
    kept = dict(revised["markets"]["selection"])
    kept.update({k: early["markets"]["selection"][k] for k in ("chosen", "alternatives", "strong", "price", "playable")
                 if k in early["markets"]["selection"]})
    if "playable" not in early["markets"]["selection"]:
        kept.pop("playable", None)  # The revision's verdict is about another read.
    kept["kept_morning"] = {"move": round(p1 - p0, 4), "revision_pick": after}
    return kept


def prematch_check(early, revised, fixture):
    """What changed between the morning forecast and the pre-match revision."""
    before = (early.get("market") or {}).get("fair_1x2")
    after = (revised.get("market") or {}).get("fair_1x2")
    shift = [round(a-b,4) for a,b in zip(after,before)] if before and after else None
    news = revised.get("news_context", [])
    return {"odds_shift": shift,
            # A higher market probability is a shorter (dropping) price, and the reverse.
            "odds_drops": [k for k,d in zip(OUTCOMES, shift or []) if d>=ODDS_SHIFT],
            "odds_rises": [k for k,d in zip(OUTCOMES, shift or []) if d<=-ODDS_SHIFT],
            "providers": [(early.get("market") or {}).get("provider"), (revised.get("market") or {}).get("provider")],
            "lineups": sorted({n["team"] for n in news if n["kind"]=="lineup"}),
            "absences": sum(n["kind"] in ("injury","suspension") for n in news),
            "pick_changed": early.get("pick") != revised.get("pick")}


def write_report(folder, report):
    fd, temp = tempfile.mkstemp(prefix=".daily-",dir=folder)
    try:
        with os.fdopen(fd,"w") as stream:
            stream.write(json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2)+"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp,folder/"daily.json")
    finally:
        Path(temp).unlink(missing_ok=True)


# Owner decision (2026-12-14): the price is the active 1X2 profile. The challenger rule kept `base`
# because the price's second-window gain (0.009) is under its 0.02 bar, on 66 live matches. Out of
# sample, six leagues 2015-26 (18,982 matches), the venue model behind `base` scored Brier 0.612 against
# 0.575 for the de-margined price, and 0.568 against 0.465 when the two were 20-30 points apart
# (Hull-Tottenham 14/12: 22 points, base read a Hull win). Applied once as a strategy decision; the
# challenger rule then runs from `market` as before. None: the rule alone decides.
OWNER_PROFILE = "market"
OWNER_DECISION = {"owner": "2026-12-14", "reason": "price beats the venue model out of sample",
                  "evidence": "docs/daily_shadow.md, Owner promotion of the price"}


def cycle(db, rows, rejected, sources, now, competitions=COMPETITIONS, origins=None, plan=None):
    zone = ZoneInfo("Europe/Rome")
    day = now.astimezone(zone).date().isoformat()
    last = db.execute("SELECT max(issued) FROM forecasts").fetchone()[0]
    strategy = db.execute("SELECT at,profile FROM strategy ORDER BY at DESC LIMIT 1").fetchone()
    since, active = (stamp(strategy[0]),strategy[1]) if strategy else (datetime(1970,1,1,tzinfo=timezone.utc),"base")
    if (last and now<stamp(last)) or now<since:
        raise ValueError("Clock rollback")
    store(db,rows)
    origins = origins or {"history":2, "scoring":2}
    results, conflicts = known_results(db,sources,now,origins["history"])
    scorable = {k:v for k,v in results.items() if v["independent_origins"]>=origins["scoring"]}
    settled, pending, rules, chosen = evaluate(db,scorable,conflicts,active,since,now,zone)
    owner = OWNER_PROFILE and not db.execute("SELECT 1 FROM strategy WHERE decision LIKE ?",
                                             (f'%"owner": "{OWNER_DECISION["owner"]}"%',)).fetchone()
    if owner and chosen==active!=OWNER_PROFILE:
        chosen = OWNER_PROFILE
        db.execute("INSERT INTO strategy VALUES (?,?,?)",(now.isoformat(),chosen,j(OWNER_DECISION)))
    elif chosen!=active:
        db.execute("INSERT INTO strategy VALUES (?,?,?)",(now.isoformat(),chosen,j(rules[chosen])))
    candidates, coverage = defaultdict(list), defaultdict(list)
    tomorrow = (now.astimezone(zone).date()+timedelta(days=1)).isoformat()
    for f in rows["fixture"]:
        # Scheduled mode issues each Rome day's forecasts that morning, never the day before.
        if stamp(f["kickoff"]).astimezone(zone).date().isoformat() in ((day,) if plan is not None else (day,tomorrow)):
            candidates[f["match_id"]].append(f)
    for c in rows["coverage"]:
        # A scan of this Rome day counts for the whole day (owner 2026-12-20): pre-match runs reuse
        # the morning's cup scan without a call, and late matches kick off more than 12 hours later.
        seen = stamp(c["observed_at"])
        if c["day"]==day and seen<=now and seen.astimezone(zone).date().isoformat()==day:
            coverage[c["competition"]].append(c)
    fully_scanned = set()
    for c, reports in coverage.items():
        latest = max(r["observed_at"] for r in reports)
        if all(r["status"]=="COMPLETE" for r in reports if r["observed_at"]==latest):
            fully_scanned.add(c)
    decisions = Counter()
    added = 0
    history = list(results.values())
    reported_finished = {r["match_id"] for r in rows["result"]}
    for key, group in sorted(candidates.items(),key=lambda x:(stamp(x[1][0]["kickoff"]),x[0])):
        latest = max(r["observed_at"] for r in group)
        current = [r for r in group if r["observed_at"]==latest]
        if len({(identity(r),r["status"]) for r in group})!=1:
            decisions["fixture_conflict"]+=1
            continue
        f = current[0]
        kickoff = stamp(f["kickoff"])
        if f["status"]!="SCHEDULED" or not now<kickoff or key in results or key in conflicts:
            decisions["not_eligible"]+=1
            continue
        if key in reported_finished:
            decisions["reported_finished"]+=1
            continue
        if now-stamp(latest)>timedelta(hours=8):
            decisions["stale_fixture"]+=1
            continue
        stored = db.execute("SELECT body FROM forecasts WHERE id=?",(key,)).fetchone()
        early = json.loads(stored[0]) if stored else None
        # This run's news plus what earlier runs stored (morning absences at the pre-match revision).
        signals, seen_news = [], set()
        for n in [n for n in rows["news"] if n["team"] in (f["home"],f["away"])] + (
                list(evidence(db,sources,now,"news",key)) if plan is not None else []):
            mark = (n["provider"],n["observed_at"],n["team"],n["kind"],n["summary"])
            if mark not in seen_news:
                seen_news.add(mark)
                signals.append(n)
        lineups = {n["team"] for n in signals if n["kind"]=="lineup" and n["match_id"]==key}
        if plan is not None:
            if early is None and not plan["issue"]:
                decisions["deferred_schedule"]+=1
                continue
            if early is not None and ("early" in early or not plan["revise"] or kickoff-now>PREMATCH_LEAD
                                      or kickoff-stamp(early["issued"])<=PREMATCH_LEAD):
                decisions["already_issued"]+=1
                continue
            if (early is not None and plan.get("await_lineups") and kickoff-now>LINEUP_FALLBACK
                    and len(lineups)<2):
                decisions["awaiting_lineups"]+=1
                continue
        elif early is not None and ("early" in early or kickoff-stamp(early["issued"])<=REVISION_WINDOW
                                    or kickoff-now>REVISION_WINDOW):
            decisions["already_issued"]+=1
            continue
        if plan is None and early is None and kickoff-now>PREMATCH_WINDOW:
            decisions["deferred_prematch_window"]+=1
            continue
        quotes = [r for r in evidence(db,sources,now,"market",key) if stamp(r["kickoff"])==kickoff]
        p = forecast(f,history,quotes,signals,now,stamp)
        if p is None:
            decisions["revision_unavailable" if early else "insufficient_verified_history"]+=1
            continue
        applied = next(n for n in (chosen, "base", "market_only", "cup_profile") if n in p["profiles"])
        if applied in ("market_only", "cup_profile"):
            decisions[f"{applied}_forecast"]+=1
        players = {}
        for r in sorted(rows["player"], key=lambda item:item["observed_at"]):
            if (r["match_id"] == key and r["team"] in (f["home"], f["away"])
                    and stamp(r["kickoff"]) == kickoff and now-timedelta(days=7) <= stamp(r["observed_at"]) <= now):
                player_key = (r["provider"], r["team"], r["player"])
                previous = players.get(player_key)
                if previous is None or previous["observed_at"] != r["observed_at"]:
                    players[player_key] = r
                elif previous != r:
                    # Do not resolve two different versions with the same timestamp.
                    players[player_key] = {"observed_at":r["observed_at"], "conflict":True}
        p["player_context"] = [r for r in players.values() if not r.get("conflict")][-80:]
        p["player_changes_probability"] = False
        p.update({**f,"issued":now.isoformat(),"applied":applied,"method":METHOD,
                  "pick":max(OUTCOMES,key=p["profiles"][applied].get)})
        if early is not None:
            # One revision with fresher data; the first forecast is kept and scored on its own.
            p["early"] = {k:early[k] for k in ("issued","applied","pick","profiles","markets","market") if k in early}
            kept = keep_morning_pick(early, p)
            if kept is not None:
                p["markets"]["selection"] = kept
            if plan is not None:
                p["prematch"] = prematch_check(early, p, f)
            db.execute("UPDATE forecasts SET issued=?, body=? WHERE id=?",(now.isoformat(),j(p),key))
            decisions["revised"]+=1
            continue
        db.execute("INSERT INTO forecasts VALUES (?,?,?,?)",(key,kickoff.isoformat(),now.isoformat(),j(p)))
        added+=1
    today = []
    for kickoff, body in db.execute("SELECT kickoff,body FROM forecasts ORDER BY kickoff,id"):
        if stamp(kickoff).astimezone(zone).date().isoformat()==day:
            today.append(json.loads(body))
    grouped = defaultdict(list)
    for r in settled:
        d=stamp(r["kickoff"]).astimezone(zone).date().isoformat()
        if d >= (now.astimezone(zone).date()-timedelta(days=7)).isoformat():
            actual=results[r["match_id"]]
            grouped[d].append({**r,"result_providers":actual["evidence_providers"],
                               "postmatch_tactical":actual["tactical"]})
    def metrics(graded):
        batches = defaultdict(list)
        for r in graded:
            batches["applied"].append(r["losses"][r["applied"]])
            for name, loss in r["losses"].items():
                batches[name].append(loss)
        return {name:{**{k:sum(r[k] for r in losses)/len(losses) for k in losses[0]},
                      "sample":len(losses)} for name, losses in sorted(batches.items())}
    settled_today=grouped.get(day,[])
    recent_days={d:{"metrics":metrics(graded),"markets":market_summary(graded),"settled":graded}
                 for d,graded in sorted(grouped.items())}

    return {"scope":"private_shadow","day":day,"generated_at":now.isoformat(),"scientific_enrollment":False,
            "calendar_count":len(candidates),"predictions_added":added,"predictions_today":today,
            "fully_scanned":sorted(fully_scanned),"missing_or_partial_competitions":sorted(set(competitions)-fully_scanned),
            "rejected_input_rows":rejected,"skips":dict(decisions),"settled_recent":settled[-100:],
            "settled_today":settled_today,"daily_metrics":metrics(settled_today),"recent_days":recent_days,
            "scored_history":len(settled),"secondary_markets":market_summary(settled),
            "revisions":revision_summary(settled),"selection":selection_summary(settled),"unsettled":pending,"quarantined_result_ids":sorted(conflicts),
            "active_profile":chosen,"previous_profile":active,"rule_checks":rules,
            "result_min_origins":origins,"history_results":len(results),
            "single_origin_history":sum(1 for r in results.values() if r["independent_origins"]<2)}


def publish_page(folder, db, report, now):
    """Write PRONOSTICI.md; a page failure never touches the stored forecasts or daily.json."""
    try:
        since = now-timedelta(days=9)
        forecasts = {}
        for kickoff, body in db.execute("SELECT kickoff,body FROM forecasts ORDER BY kickoff,id"):
            if stamp(kickoff) >= since:
                p = json.loads(body)
                forecasts[p["match_id"]] = p
        ff_daily_page.write(folder,ff_daily_page.render(report,forecasts,ff_daily_page.team_names(folder),now))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,ZeroDivisionError,sqlite3.Error):
        (folder/ff_daily_page.PAGE).unlink(missing_ok=True)


def run(folder, now=None, *, competitions=COMPETITIONS, verified_private_hosted=False, plan=None, phase=None):
    if os.environ.get("GITHUB_ACTIONS")=="true" and not verified_private_hosted:
        raise ValueError("Private shadow cycle is disabled on hosted CI")
    now = now or datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise ValueError("UTC offset required")
    now = now.astimezone(timezone.utc)
    folder = root_dir(folder)
    lockfd = os.open(folder/".shadow.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(lockfd,"rb") as lock:
        import fcntl
        s = os.fstat(lock.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077 or s.st_uid!=os.getuid():
            raise ValueError("Unsafe writer lock")
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        rules = read(folder/"source-policy.json",100000)
        sources, origins = policy(rules), origin_rules(rules)
        payload = read(folder/"snapshot.json",24*1024*1024)
        rows, rejected = snapshot(payload,sources,now)
        dbpath = folder/"shadow.sqlite3"
        for path in (dbpath,folder/"shadow.sqlite3-journal"):
            if path.exists() or path.is_symlink():
                file_mode(path)
        if not dbpath.exists():
            fd = os.open(dbpath,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            os.close(fd)
        db = sqlite3.connect(dbpath,timeout=1)
        try:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            import ff_daily_cup
            ff_daily_cup.RATINGS = ff_daily_cup.load_ratings(folder)  # Elo challenger of cup matches.
            import ff_daily_model
            ff_daily_model.ABSENCES = ff_daily_cup.load_absences(folder)  # Absence index challenger.
            report = cycle(db,rows,rejected,sources,now,competitions,origins,plan)
            if phase:
                report["phase"] = phase
            intake = payload.get("intake",{})
            if isinstance(intake,dict) and intake.get("supplement") in ("absent","stale_or_future","invalid","included"):
                report["supplement_status"] = intake["supplement"]
            db.commit()
            write_report(folder,report)
            publish_page(folder,db,report,now)
        finally:
            db.close()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state",required=True)
    args = parser.parse_args()
    os.umask(0o077)
    result = run(args.state)
    print(j({k:result[k] for k in ("scope","day","calendar_count","predictions_added",
                                  "scored_history","active_profile","missing_or_partial_competitions")}))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
