"""Bet of the day and virtual bankroll of the private shadow (owner 2026-12-21).

Each cycle before the day's first kickoff the engine builds the day's bet from its priced forecasts:

- candidates: in every forecast of the day the straight win (1 or 2) at its de-margined price, and the
  pick or an alternative above its family's threshold, if they have a real price. Price order: bet365,
  then the best single bookmaker, then the bookmakers' average (consensus feed).
- bet: always a single (owner review 2026-12-29), from the first tier that has one, the most likely:
  a straight win at MIN_WIN+ and odds MIN_ODDS+; a straight win at MIN_SAFE+; any other priced read
  above its threshold at FALLBACK_ODDS+. Eleven seasons at bet365 prices, 2015-20 / 2020-27: the
  former rule (most likely double or triple, double chances included) returned -9.9% / -5.3%, this one
  -2.9% / -0.9%. Every leg pays the margin again, and double chances carry about twice the margin of
  a straight favourite. None of the two is a profit: the expected value is shown with every bet.
- stake: flat STAKE units (1 unit = 1% of the start), at most 5% of the bankroll.

The bet is fixed once its first leg kicks off. Past days without a saved bet are rebuilt once
with the same rule from the stored forecasts and the prices seen before each day's first kickoff
(marked "rebuilt"). Outcomes come from the stored results; the bankroll moves on settled bets.
"""
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

import ff_daily
import ff_daily_markets as markets
import ff_daily_model as model
import ff_daily_select as select

FILE = "giocata.json"
ROME = ZoneInfo("Europe/Rome")
START = 100.0
MIN_EV = 0.03          # "Value" bet: expected value at its price of at least +3%.
MIN_WIN = 0.60         # Straight win of the first tier.
MIN_SAFE = 0.68        # Straight win under MIN_ODDS.
MIN_ODDS = 1.40        # Odds of the first tier: below, the bet pays little for the risk it still carries.
FALLBACK_ODDS = 1.30   # Odds of a read that is not a straight win.
MIN_LEG_ODDS = 1.10    # A price under this adds risk for almost nothing.
RULE = 4               # Bumped when past rebuilt days must be redone; the 2026-12-29 rule only starts from its day.
STAKE = 1.0
MIN_STAKE = 0.5
QUOTE_HOURS = 36
B365 = "b365"


def load(folder):
    path = Path(folder) / FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("days"), dict) else None


def rome_day(iso):
    return datetime.fromisoformat(iso).astimezone(ROME).date().isoformat()


def quotes(rows, match_id, now):
    """(key, side) -> {"b365", "best", "best_book", "consensus"} from each book's latest price before now."""
    latest = {}
    for r in rows:
        if r.get("match_id") != match_id:
            continue
        try:
            at = datetime.fromisoformat(r["observed_at"])
            kind, prices = r.get("market", "1X2_FT"), r["decimal"]
        except (KeyError, TypeError, ValueError):
            continue
        names = [(kind[4:], "yes"), (kind[4:], "no")] if kind.startswith("KEY:") else model.VIEW_MARKETS.get(kind)
        if (names is None or not isinstance(prices, list) or len(prices) != len(names)
                or not now - timedelta(hours=QUOTE_HOURS) <= at <= now
                or not all(isinstance(x, (int, float)) and 1.01 <= x <= 1000 for x in prices)):
            continue
        k = (r.get("provider"), r.get("bookmaker"), kind)
        if k not in latest or latest[k][0] < at:
            latest[k] = (at, names, prices)
    out = {}
    for (_, book, _), (_, names, prices) in sorted(latest.items(), key=lambda x: str(x[0])):
        for name, price in zip(names, prices):
            price = model.net_odds(book, price)
            q = out.setdefault(name, {})
            if book in model.CONSENSUS:
                q["consensus"] = max(q.get("consensus", 0), price)
            else:
                if book == B365:
                    q["b365"] = price
                if price > q.get("best", 0):
                    q["best"], q["best_book"] = price, book
    return out


def price_of(q):
    """The price a leg is played at, and where it comes from."""
    if not q:
        return None, None
    if q.get("b365"):
        return q["b365"], "bet365"
    if q.get("best"):
        return q["best"], q["best_book"]
    if q.get("consensus"):
        return q["consensus"], "media bookmaker"
    return None, None


def tier(key, side, p, odds):
    """Preference of a priced read for the bet of the day (0 first), or None if it is not a candidate."""
    if key in ("home", "away") and side == "yes":
        if p >= MIN_WIN and odds >= MIN_ODDS:
            return 0
        return 1 if p >= MIN_SAFE and odds >= MIN_LEG_ODDS else None
    return 2 if odds >= FALLBACK_ODDS else None


def straight(forecast):
    """The two straight wins at the de-margined price, when the forecast has one."""
    profiles = forecast.get("profiles") or {}
    prof = next((profiles[n] for n in ("market_only", "market") if profiles.get(n)), None) or {}
    return [{"key": k, "side": "yes", "probability": prof[k], "family": "1X2"}
            for k in ("home", "away") if isinstance(prof.get(k), (int, float))]


def legs(forecasts, market_rows, now):
    """Best candidate of each forecast not yet started: lowest tier, then the most likely."""
    out = []
    for f in forecasts:
        sel = (f.get("markets") or {}).get("selection") or {}
        if not sel.get("chosen") or datetime.fromisoformat(f["kickoff"]) <= now:
            continue
        qs = quotes(market_rows, f["match_id"], now)
        reads = [(x, i == 0) for i, x in enumerate([sel["chosen"]] + list(sel.get("alternatives") or []))]
        seen = {(x["key"], x["side"]) for x, _ in reads}
        reads += [(x, False) for x in straight(f) if (x["key"], x["side"]) not in seen]
        best = None
        for x, main in reads:
            p, fam = x.get("probability"), x.get("family") or select.family(x["key"])
            win = x["key"] in ("home", "away") and x["side"] == "yes"
            if p is None or p < (MIN_WIN if win else select.no_bet_threshold(fam)):
                continue
            odds, book = price_of(qs.get((x["key"], x["side"])))
            t = tier(x["key"], x["side"], p, odds) if odds else None
            if t is None:
                continue
            leg = {"match_id": f["match_id"], "kickoff": f["kickoff"], "competition": f.get("competition"),
                   "key": x["key"], "side": x["side"], "family": fam, "p": round(p, 4), "odds": round(odds, 3),
                   "book": book, "main": main, "tier": t, "ev": round(p * odds - 1, 4)}
            if best is None or rank(leg) > rank(best):
                best = leg
        if best:
            alt = alternative((f.get("markets") or {}).get("combos"), best["p"])
            if alt:
                best["alt"] = alt
            out.append(best)
    return out


def rank(leg):
    return -leg["tier"], leg["p"], leg["ev"]


def alternative(combos, p):
    """The likeliest combo of the leg's match above the leg's probability (owner 2026-12-22): shown under
    the bet to play instead when bet365 pays its minimum odds, and tracked next to the bet. It has no
    real price, so the bet and the bankroll stay on the priced leg."""
    better = [(c["p"], k, c) for k, c in (combos or {}).items()
              if k in markets.COMBOS and isinstance(c, dict) and c.get("p", 0) > p]
    if not better:
        return None
    _, key, c = max(better)
    return {"key": key, "label": c.get("label"), "p": c["p"], "min_odds": c.get("min_odds")}


def risk(p):
    return "basso" if p >= 0.70 else "medio" if p >= 0.55 else "alto"


NOTES = {1: f"favorita sotto quota {MIN_ODDS:.2f}: nessuna vittoria secca più ricca oggi",
         2: "nessuna vittoria secca giocabile oggi: esito con margine del bookmaker più alto"}


def choose(cands, bankroll):
    """Single bet of the day from the candidates, or (None, reason)."""
    if not cands:
        return None, "nessun esito giocabile con una quota"
    leg = max(cands, key=rank)
    stake = min(STAKE, max(MIN_STAKE, round(bankroll * 0.05 * 2) / 2))
    return {"legs": [dict(leg)], "p": leg["p"], "odds": leg["odds"], "ev": leg["ev"], "stake": stake,
            "risk": risk(leg["p"]), "value": leg["ev"] >= MIN_EV, "kind": "singola",
            "note": NOTES.get(leg["tier"])}, None


def settle(entry, results):
    """won / lost / pending and profit in units, from the stored results."""
    if not entry.get("legs"):
        return {"status": "none", "profit": 0.0, "hits": [], "alt_hits": []}
    hits, alt_hits = [], []
    for leg in entry["legs"]:
        r = results.get(leg["match_id"])
        truth = ff_daily.settled_truth(r["score"], r.get("tactical", [])) if r else {}
        y = truth.get(leg["key"])
        hits.append(None if y is None else int(y if leg["side"] == "yes" else 1 - y))
        alt_hits.append(markets.combo_hit(leg["alt"]["key"], r["score"]) if r and leg.get("alt") else None)
    out = {"hits": hits, "alt_hits": alt_hits}
    if 0 in hits:
        return {**out, "status": "lost", "profit": -entry["stake"]}
    if None in hits:
        return {**out, "status": "pending", "profit": 0.0}
    return {**out, "status": "won", "profit": round(entry["stake"] * (entry["odds"] - 1), 2)}


def alt_track(days, results):
    """Settled legs that had an alternative: how often the bet's leg and the alternative landed."""
    n = leg_hit = alt_hit = 0
    leg_p = alt_p = 0.0
    for e in days.values():
        st = settle(e, results)
        for leg, h, a in zip(e.get("legs") or [], st["hits"], st["alt_hits"]):
            if leg.get("alt") and h is not None and a is not None:
                n += 1
                leg_hit += h
                alt_hit += a
                leg_p += leg["p"]
                alt_p += leg["alt"]["p"]
    if not n:
        return {"n": 0}
    return {"n": n, "leg_hit": round(leg_hit / n, 3), "alt_hit": round(alt_hit / n, 3),
            "leg_p": round(leg_p / n, 3), "alt_p": round(alt_p / n, 3)}


def bankroll(days, results, before=None):
    total = START
    for day in sorted(days):
        if before is not None and day >= before:
            break
        total += settle(days[day], results)["profit"]
    return round(total, 2)


def build_day(day, forecasts, market_rows, now, days, results):
    todays = [f for f in forecasts if rome_day(f["kickoff"]) == day]
    cap = bankroll(days, results, before=day)
    cands = legs(todays, market_rows, now)
    bet, reason = choose(cands, cap)
    entry = {"day": day, "made_at": now.astimezone(timezone.utc).isoformat(), "bankroll_before": cap,
             "candidates": len(cands), "pool": "singola"}
    if bet:
        entry.update(bet)
    else:
        entry.update(legs=[], reason=reason, best_seen=None)
    return entry


def locked(entry, now):
    return any(datetime.fromisoformat(x["kickoff"]) <= now for x in entry.get("legs") or [])


def read_store(folder, now):
    folder = Path(folder)
    rules = ff_daily.read(folder / "source-policy.json", 100000)
    db = sqlite3.connect(f"file:{folder / 'shadow.sqlite3'}?mode=ro", uri=True)
    try:
        results = ff_daily.known_results(db, ff_daily.policy(rules), now, 1)[0]
        forecasts = []
        for (body,) in db.execute("select body from forecasts"):
            try:
                forecasts.append(json.loads(body))
            except ValueError:
                continue
        market = []
        for (body,) in db.execute("select body from evidence where kind='market'"):
            try:
                market.append(json.loads(body))
            except ValueError:
                continue
    finally:
        db.close()
    return forecasts, market, results


def update(folder, now, store=None):
    """Build (or keep, once started) today's bet; rebuild missing past days once. Returns today's entry."""
    folder = Path(folder)
    forecasts, market, results = store if store is not None else read_store(folder, now)
    data = load(folder) or {"start": START, "days": {}}
    days = data["days"]
    today = now.astimezone(ROME).date().isoformat()
    if data.get("rule") != RULE:
        for day in [d for d, e in days.items() if e.get("rebuilt") or (not e.get("legs") and d < today)]:
            del days[day]
        data["rule"] = RULE
    by_day = {}
    for f in forecasts:
        try:
            by_day.setdefault(rome_day(f["kickoff"]), []).append(f)
        except (KeyError, TypeError, ValueError):
            continue
    for day in sorted(d for d in by_day if d < today and d not in days):
        first = min(datetime.fromisoformat(f["kickoff"]) for f in by_day[day])
        entry = build_day(day, forecasts, market, first - timedelta(minutes=1), days, results)
        entry["rebuilt"] = True
        days[day] = entry
    current = days.get(today)
    if today in by_day and not (current and locked(current, now)):
        days[today] = build_day(today, forecasts, market, now, days, results)
    tmp = folder / (FILE + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(folder / FILE)
    return days.get(today)
