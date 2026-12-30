"""Weekly live auto-recalibration of the private shadow (owner 2026-12-21).

Every Sunday night, after the results are in, the engine refits on its own settled live picks:

- a logit shift per market family, on top of ff_daily_recalibration.json (fitted on ten seasons,
  it stays the prior). The live target is shrunk towards no shift with SHRINK pseudo-picks, so
  50 picks move a family little and 300 almost fully; it moves at most STEP a week.
- the pick threshold per family (68%, Gol squadra 60%): two points down when the picks just under
  it landed above what they stated with BAND_N picks and a one-sided 90% margin, two points up
  when the picks just over it landed below.

Families read from the price (1X2, goals, team goals, BTTS) take no shift (owner review 2026-12-29).

A family has no shift until it has MIN_FAMILY settled live picks. A new shift is kept only if, refitted
without the last HOLD_DAYS (14) days, it predicts those days clearly better than the one in use (log loss
gain above its one-sided 90% margin); otherwise the previous one stays. Owner 2026-12-30: at 60 picks shots
on target had gone up 2 points on a gain of 0.0001, against the season replay (62.6% landed for 67.9%). Every run, kept or
not, is logged in the file's history (shown on the page and in the Sunday Telegram report).
The models' frozen parameters (counts, base rates, reliability) are never touched here.

Combos (owner 2026-12-22): the correction added to each combo's matrix probability starts from the
ten-season one (ff_daily_markets.COMBOS) and moves towards the live gap (landed minus matrix) of every
settled forecast where the combo was in band, shown or not, with COMBO_PRIOR pseudo-matches behind the
ten-season value and at most COMBO_STEP a week. A combo whose correction reaches zero is no longer shown
(no edge left); it keeps being tracked and comes back if the live results turn.
"""
from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path
import sqlite3

import ff_daily
import ff_daily_markets as markets
import ff_daily_select as select

FILE = "recalibration-auto.json"
SHRINK = 150        # Pseudo-picks behind "no live shift".
STEP = 0.10         # Largest weekly move of a family shift (logit; about 2 points at 70%).
LIMIT = 0.50        # Largest shift overall (about 10 points at 70%).
MIN_FAMILY = 150    # Settled live picks before a family has a shift at all (20 until 2026-12-30).
HOLD_DAYS = 14
MIN_HOLD = 30       # Recent picks needed to judge a new shift.
MIN_TRAIN = 50      # Older picks needed to fit the shift that is judged.
THR_STEP, THR_BAND = 0.02, 0.04
THR_MIN, THR_MAX = 0.58, 0.76
BAND_N = 40
Z = 1.2816          # One-sided 90%.
KEEP = 60           # History entries kept.
COMBO_PRIOR = 500   # Pseudo-matches behind the ten-season combo correction.
COMBO_STEP = 0.02   # Largest weekly move of a combo correction (2 points).
COMBO_LIMIT = (-0.10, 0.10)
COMBO_MIN = 30      # Settled live matches before a combo correction moves.


def load(folder):
    path = Path(folder) / FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def active_shift(data):
    """Saved shifts still in use: families not read from the price, with MIN_FAMILY picks at the last refit."""
    fams = (((data or {}).get("history") or [{}])[-1] or {}).get("families") or {}
    return {k: v for k, v in ((data or {}).get("shift") or {}).items()
            if not select.auto_exempt(k) and (fams.get(k) or {}).get("n", 0) >= MIN_FAMILY}


def picks(db_path, rules, now):
    """Settled live picks: date, family, raw probability (before any recalibration) and hit."""
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        results = ff_daily.known_results(db, ff_daily.policy(rules), now, 1)[0]
        bodies = list(db.execute("select id, body from forecasts"))
    finally:
        db.close()
    out = []
    for mid, body in bodies:
        r = results.get(mid)
        if not r:
            continue
        try:
            p = json.loads(body)
            ch = ((p.get("markets") or {}).get("selection") or {}).get("chosen")
            if not ch:
                continue
            truth = ff_daily.settled_truth(r["score"], r.get("tactical", []))
            if ch["key"] not in truth:
                continue
            y = truth[ch["key"]]
            raw = float(ch.get("raw_probability", ch["probability"]))
            out.append({"date": p["kickoff"][:10], "key": ch["key"], "family": ch.get("family") or select.family(ch["key"]),
                        "raw": raw, "hit": int(y if ch.get("side", "yes") == "yes" else 1 - y)})
        except (KeyError, TypeError, ValueError):
            continue
    out.sort(key=lambda x: x["date"])
    return out


def combo_rows(db_path, rules, now):
    """Settled live forecasts with combos: date, combo, matrix probability and outcome."""
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        results = ff_daily.known_results(db, ff_daily.policy(rules), now, 1)[0]
        bodies = list(db.execute("select id, body from forecasts"))
    finally:
        db.close()
    out = []
    for mid, body in bodies:
        r = results.get(mid)
        if not r:
            continue
        try:
            p = json.loads(body)
            mk = p.get("markets") or {}
            models = mk.get("combo_models") or {k: c["p_model"] for k, c in (mk.get("combos") or {}).items()}
            for key, pm in models.items():
                hit = markets.combo_hit(key, r["score"])
                if hit is not None:
                    out.append({"date": p["kickoff"][:10], "key": key, "p": float(pm), "hit": hit})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    out.sort(key=lambda x: x["date"])
    return out


def combo_fit(rows, previous):
    """New correction per combo: ten-season value shrunk towards the live gap, at most COMBO_STEP a week."""
    out = dict(previous)
    by = {}
    for x in rows:
        by.setdefault(x["key"], []).append(x)
    for key, L in by.items():
        if key not in markets.COMBOS or len(L) < COMBO_MIN:
            continue
        n, prior = len(L), markets.COMBOS[key][2]
        gap = sum(x["hit"] - x["p"] for x in L) / n
        target = (n * gap + COMBO_PRIOR * prior) / (n + COMBO_PRIOR)
        prev = previous.get(key, prior)
        new = prev + max(-COMBO_STEP, min(COMBO_STEP, target - prev))
        out[key] = round(max(COMBO_LIMIT[0], min(COMBO_LIMIT[1], new)), 4)
    return out


def apply(data):
    """Install a loaded auto-recalibration in the engine: family shifts, thresholds and combo corrections."""
    select.use_auto({**data, "shift": active_shift(data)} if isinstance(data, dict) else data)
    markets.use_combo_shift((data or {}).get("combo_shift"))


def prob(x, shift):
    return select.shown_probability(x["raw"], x["family"], auto={"shift": shift})


def logloss(rows, shift):
    if not rows:
        return None
    return sum(-math.log(min(max(prob(x, shift) if x["hit"] else 1 - prob(x, shift), 1e-9), 1)) for x in rows) / len(rows)


def clear_gain(rows, old, new):
    """The new shift beats the old one on these picks beyond a one-sided 90% margin (paired log loss)."""
    d = [logloss([x], old) - logloss([x], new) for x in rows]
    n, mean = len(d), sum(d) / len(d)
    return mean > Z * math.sqrt(sum((v - mean) ** 2 for v in d) / (n - 1) / n) and mean > 1e-9


def best_shift(rows, fam):
    """Family shift with the lowest log loss on these picks (grid of 0.01 within LIMIT)."""
    grid = [i / 100 for i in range(-int(LIMIT * 100), int(LIMIT * 100) + 1)]
    return min(grid, key=lambda d: (logloss(rows, {fam: d}), abs(d)))


def fit(rows, previous, least=MIN_FAMILY):
    """New shift per family: shrunk live target, at most STEP from the previous value."""
    out = dict(previous)
    fams = {}
    for x in rows:
        if not select.auto_exempt(x["family"]):
            fams.setdefault(x["family"], []).append(x)
    for fam, L in fams.items():
        if len(L) < least:
            continue
        target = best_shift(L, fam) * len(L) / (len(L) + SHRINK)
        prev = previous.get(fam, 0.0)
        new = prev + max(-STEP, min(STEP, target - prev))
        out[fam] = round(max(-LIMIT, min(LIMIT, new)), 3)
    return out


def thresholds(rows, shift, previous):
    """Per-family pick threshold, moved by THR_STEP only on a clear edge (or lack of it)."""
    out = dict(previous)
    fams = {}
    for x in rows:
        fams.setdefault(x["family"], []).append((prob(x, shift), x["hit"]))
    for fam, L in fams.items():
        cur = previous.get(fam, select.NO_BET_FAMILY.get(fam, select.NO_BET))

        def band(lo, hi):
            sub = [(p, h) for p, h in L if lo <= p < hi]
            if len(sub) < BAND_N:
                return None
            n = len(sub)
            hit = sum(h for _, h in sub) / n
            return hit, sum(p for p, _ in sub) / n, Z * math.sqrt(max(hit * (1 - hit), 1e-6) / n)

        below, above = band(cur - THR_BAND, cur), band(cur, cur + THR_BAND)
        if below and below[0] - below[2] >= below[1] and cur - THR_STEP >= THR_MIN:
            cur = cur - THR_STEP
        elif above and above[0] + above[2] < above[1] and cur + THR_STEP <= THR_MAX:
            cur = cur + THR_STEP
        out[fam] = round(cur, 2)
    return {f: v for f, v in out.items() if abs(v - select.NO_BET_FAMILY.get(f, select.NO_BET)) > 1e-9}


def points(shift):
    """A logit shift read as points at 70%."""
    return round((1 / (1 + math.exp(-(logit(0.7) + shift))) - 0.7) * 100, 1)


def due(current, day):
    """Sunday night, or the first night after a missed Sunday; never twice in a week."""
    last = ((current or {}).get("history") or [{}])[-1].get("day")
    d = date.fromisoformat(day)
    if last and (d - date.fromisoformat(last)).days < 7:
        return False
    return d.weekday() == 6 or bool(last and (d - date.fromisoformat(last)).days >= 8)


def update(folder, now, day, rules=None, rows=None, combos=None):
    """Refit and save the weekly auto-recalibration. Returns the history entry (or None if not due)."""
    folder = Path(folder)
    current = load(folder) or {}
    if not select.auto_enabled() or not due(current, day):
        return None
    if rows is None:
        rules = rules if rules is not None else ff_daily.read(folder / "source-policy.json", 100000)
        rows = picks(folder / "shadow.sqlite3", rules, now)
    if combos is None:
        try:
            rules = rules if rules is not None else ff_daily.read(folder / "source-policy.json", 100000)
            combos = combo_rows(folder / "shadow.sqlite3", rules, now)
        except (OSError, ValueError, sqlite3.Error):
            combos = []
    combos = [x for x in combos if x["date"] <= day]
    rows = [x for x in rows if x["date"] <= day]
    old_shift = {k: float(v) for k, v in (current.get("shift") or {}).items()}
    prev_shift = active_shift(current)
    prev_thr = {k: float(v) for k, v in (current.get("thresholds") or {}).items()}
    cut = (date.fromisoformat(day) - timedelta(days=HOLD_DAYS - 1)).isoformat()
    counts = {}
    for x in rows:
        counts[x["family"]] = counts.get(x["family"], 0) + 1
    # Only the picks a shift can move judge it.
    own = [x for x in rows if not select.auto_exempt(x["family"]) and counts[x["family"]] >= MIN_FAMILY]
    train, test = [x for x in own if x["date"] < cut], [x for x in own if x["date"] >= cut]
    cand = fit(rows, prev_shift)
    check = fit(train, prev_shift, MIN_TRAIN)
    ll_old, ll_new = logloss(test, prev_shift), logloss(test, check)
    if not own:
        kept, reason = False, f"nessuna famiglia fuori dalle quote ha ancora {MIN_FAMILY} pick live"
    elif len(test) < MIN_HOLD:
        kept, reason = False, f"solo {len(test)} pick verificati nelle ultime 2 settimane (servono {MIN_HOLD})"
    elif len(train) < MIN_TRAIN or check == prev_shift:
        kept, reason = False, f"{len(train)} pick prima delle ultime 2 settimane: troppo pochi per verificare la correzione"
    elif not clear_gain(test, prev_shift, check):
        kept, reason = False, "la nuova correzione non migliorava in modo netto le ultime 2 settimane"
    else:
        kept, reason = True, "migliora in modo netto le ultime 2 settimane"
    shift = cand if kept else prev_shift
    thr = thresholds(rows, shift, prev_thr)
    changes = []
    for fam in sorted(set(shift) | set(old_shift)):
        a, b = old_shift.get(fam, 0.0), shift.get(fam, 0.0)
        if abs(b - a) >= 0.005:
            changes.append(f"{fam}: correzione {points(a):+.1f} → {points(b):+.1f} pt")
    for fam in sorted(set(thr) | set(prev_thr)):
        a = prev_thr.get(fam, select.NO_BET_FAMILY.get(fam, select.NO_BET))
        b = thr.get(fam, select.NO_BET_FAMILY.get(fam, select.NO_BET))
        if abs(b - a) >= 0.005:
            changes.append(f"{fam}: soglia {a:.0%} → {b:.0%}")
    prev_combo = {k: float(v) for k, v in (current.get("combo_shift") or {}).items()}
    combo_shift = combo_fit(combos, prev_combo)
    for key in sorted(set(combo_shift) | set(prev_combo)):
        a = prev_combo.get(key, markets.COMBOS[key][2]) if key in markets.COMBOS else 0.0
        b = combo_shift.get(key, a)
        if abs(b - a) >= 0.0005:
            changes.append(f"{markets.COMBOS[key][0]}: correzione {a * 100:+.1f} → {b * 100:+.1f} pt"
                           + (" (non più proposto)" if b <= 0 < a else " (di nuovo proposto)" if a <= 0 < b else ""))
    combo_stats = {}
    for x in combos:
        g = combo_stats.setdefault(x["key"], [0, 0, 0.0])
        g[0] += 1
        g[1] += x["hit"]
        g[2] += x["p"]
    fams = {}
    for x in rows:
        g = fams.setdefault(x["family"], [0, 0, 0.0])
        g[0] += 1
        g[1] += x["hit"]
        g[2] += prob(x, shift)
    entry = {"day": day, "at": now.astimezone(timezone.utc).isoformat(), "n": len(rows), "n_test": len(test),
             "logloss_old": round(ll_old, 4) if ll_old is not None else None,
             "logloss_new": round(ll_new, 4) if ll_new is not None else None,
             "kept": kept, "reason": reason, "changes": changes,
             "shift": shift, "thresholds": thr,
             "families": {f: {"n": n, "hit": round(h / n, 3), "pred": round(q / n, 3)} for f, (n, h, q) in fams.items()},
             "combo_shift": combo_shift,
             "combos": {k: {"n": n, "hit": round(h / n, 3), "model": round(q / n, 3)} for k, (n, h, q) in combo_stats.items()}}
    history = (current.get("history") or [])[-(KEEP - 1):] + [entry]
    data = {"version": day, "shift": shift, "thresholds": thr, "combo_shift": combo_shift, "history": history}
    tmp = folder / (FILE + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(folder / FILE)
    apply(data)
    return entry

