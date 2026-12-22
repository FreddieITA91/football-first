"""Bet of the day and virtual bankroll of the private shadow (owner 2026-12-21).

Each cycle before the day's first kickoff the engine builds the day's bet from its strong picks:

- legs: strong forecasts (⭐) whose pick, or an alternative of the same match, is above its family's
  threshold and has a real price. When the strong picks alone give no bet, every forecast above its
  threshold is a candidate (owner 2026-12-22: a bet every day, the most likely one). Price order: bet365, then the best single bookmaker, then the
  bookmakers' average (consensus feed). Picks without any price cannot be legs: a made-up price
  would make the bankroll fiction.
- bet: every single and every multiple of 2-3 legs from different matches with a combined
  probability of at least MIN_P and odds of at least MIN_ODDS; the most likely one is the bet of the
  day (owner 2026-12-22), the best expected value p x odds - 1 breaking ties. Live data 2026-12-09..20: no strong pick had a
  positive expected value at its price (1X2 and goal picks are read from the price itself), so a
  value-only rule would never bet; the expected value is shown with every bet instead.
- stake: by risk (combined probability >= 70% low: 2 units, >= 55% medium: 1, else 0.5; 1 unit =
  1% of the 100-unit start), x1.5 when the expected value is at least MIN_EV, at most 5% of the
  bankroll. Days with few matches fall back to odds from FALLBACK_ODDS, then to a probability under
  MIN_P, so that there is a bet whenever a priced pick exists (owner 2026-12-22).

The bet is fixed once its first leg kicks off. Past days without a saved bet are rebuilt once
with the same rule from the stored forecasts and the prices seen before each day's first kickoff
(marked "rebuilt"). Outcomes come from the stored results; the bankroll moves on settled bets.
"""
from datetime import datetime, timedelta, timezone
import itertools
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
MIN_EV = 0.03          # "Value" bet: expected value at its prices of at least +3%.
MIN_P = 0.55           # Combined probability of the bet.
MIN_ODDS = 1.40        # Combined odds: below, the bet pays too little for the risk it still carries.
FALLBACK_ODDS = 1.30   # Days with few matches: a likely bet a bit under MIN_ODDS beats no bet (owner 2026-12-22).
MIN_LEG_ODDS = 1.10    # A leg priced under this adds risk for almost nothing.
MAX_LEGS = 3
RULE = 4               # Bumped when the choice changes: past rebuilt days and days without a bet are redone.
STAKE = {"basso": 2.0, "medio": 1.0, "alto": 0.5}  # Units by risk.
VALUE_BONUS = 1.5
MIN_STAKE, MAX_STAKE = 0.5, 5.0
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


def legs(forecasts, market_rows, now, strong_only=True):
    """Most likely playable leg per forecast not yet started (strong ones only unless told otherwise)."""
    out = []
    for f in forecasts:
        sel = (f.get("markets") or {}).get("selection") or {}
        if (strong_only and not sel.get("strong")) or not sel.get("chosen"):
            continue
        if datetime.fromisoformat(f["kickoff"]) <= now:
            continue
        qs = quotes(market_rows, f["match_id"], now)
        best = None
        for i, x in enumerate([sel["chosen"]] + list(sel.get("alternatives") or [])):
            p, fam = x.get("probability"), x.get("family") or select.family(x["key"])
            if p is None or p < select.no_bet_threshold(fam):
                continue
            odds, book = price_of(qs.get((x["key"], x["side"])))
            if not odds or odds < MIN_LEG_ODDS:
                continue
            leg = {"match_id": f["match_id"], "kickoff": f["kickoff"], "competition": f.get("competition"),
                   "key": x["key"], "side": x["side"], "family": fam, "p": round(p, 4), "odds": round(odds, 3),
                   "book": book, "main": i == 0, "ev": round(p * odds - 1, 4)}
            if best is None or (leg["p"], leg["ev"]) > (best["p"], best["ev"]):
                best = leg
        if best:
            alt = alternative((f.get("markets") or {}).get("combos"), best["p"])
            if alt:
                best["alt"] = alt
            out.append(best)
    return out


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


def choose(cands, bankroll):
    """Bet of the day from the candidate legs, or (None, reason, best option seen).

    Among singles and multiples with a combined probability of at least MIN_P and odds of at least
    MIN_ODDS, the most likely one (best expected value on ties). Stake by risk (STAKE units),
    VALUE_BONUS times that when the expected value clears MIN_EV."""
    options = []
    for n in range(1, min(MAX_LEGS, len(cands)) + 1):
        for combo in itertools.combinations(cands, n):
            p = math.prod(x["p"] for x in combo)
            odds = math.prod(x["odds"] for x in combo)
            options.append((combo, p, odds, p * odds - 1))
    if not options:
        return None, "nessun pronostico sopra soglia con una quota", None
    top = max(options, key=lambda o: o[3])
    seen = {"legs": len(top[0]), "p": round(top[1], 4), "odds": round(top[2], 3), "ev": round(top[3], 4)}
    good, note = [], None
    for min_p, min_odds, why in ((MIN_P, MIN_ODDS, None),
                                 (MIN_P, FALLBACK_ODDS, f"quota sotto {MIN_ODDS:.2f}: giornata con pochi pronostici"),
                                 (0.0, MIN_ODDS, f"probabilità sotto {MIN_P:.0%}: giornata con pochi pronostici")):
        good = [o for o in options if o[1] >= min_p and o[2] >= min_odds]
        if good:
            note = why
            break
    if not good:
        return None, f"nessuna combinazione con quota da {FALLBACK_ODDS:.2f}", seen
    combo, p, odds, ev = max(good, key=lambda o: (round(o[1], 4), o[3]))
    level = risk(p)
    stake = STAKE[level] * (VALUE_BONUS if ev >= MIN_EV else 1)
    stake = min(MAX_STAKE, max(MIN_STAKE, round(min(stake, bankroll * 0.05) * 2) / 2))
    return {"legs": [dict(x) for x in sorted(combo, key=lambda x: x["kickoff"])], "p": round(p, 4),
            "odds": round(odds, 3), "ev": round(ev, 4), "stake": stake, "risk": level, "value": ev >= MIN_EV,
            "kind": "singola" if len(combo) == 1 else f"multipla ({len(combo)})", "note": note}, None, seen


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
    bet, reason, seen = choose(cands, cap)
    pool = "forti"
    if not bet:
        wide = legs(todays, market_rows, now, strong_only=False)
        if len(wide) > len(cands):
            cands, pool = wide, "sopra soglia"
            bet, reason, seen = choose(cands, cap)
    entry = {"day": day, "made_at": now.astimezone(timezone.utc).isoformat(), "bankroll_before": cap,
             "candidates": len(cands), "pool": pool}
    if bet:
        entry.update(bet)
    else:
        entry.update(legs=[], reason=reason, best_seen=seen)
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
