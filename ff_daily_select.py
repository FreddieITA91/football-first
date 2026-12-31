"""Per-match market choice, match patterns and price check for the private shadow.

Never modifies frozen FF-P0. Parameters are frozen in ff_daily_selection.json, learned on
football-data.co.uk 2024-25 and 2025-26 (six leagues) and checked once on 2026-27; see
docs/daily_shadow.md, "Market choice and price check". They are not refitted on live outcomes.

- Count models v2: one Poisson regression per stat (corners, cards, shots, shots on target)
  on the two clubs' venue history, a cross-signal (shots for corners, fouls for cards,
  shots on target for shots and vice versa) and the strength implied by the 1X2 price.
- Market choice: every market's probability is calibrated, then scored by how far it sits
  from the league's base rate, weighted by how reliable that market family proved out of
  sample. The best score is the chosen market; below the frozen "strong" threshold the
  match is flagged as hard to read.
- Price check: a forecast is only marked as worth playing when a priced market (1X2 or
  over/under 2.5) offers odds above the minimum fair price plus a safety margin.
"""
from collections import defaultdict
import json
import math
import re
from pathlib import Path

import ff_daily_markets as markets

PARAMS = json.loads((Path(__file__).resolve().parent / "ff_daily_selection.json").read_text(encoding="utf-8"))
# kind -> (venue metric, cross-signal metric) as stored in tactical evidence.
FIELDS = {"corners": ("corners", "shots"), "cards": ("cards", "fouls"),
          "shots": ("shots", "shots_on_target"), "sot": ("shots_on_target", "shots")}
SHRINK = 3.0
FAMILY = {"corners": "Angoli", "cards": "Cartellini", "shots": "Tiri", "sot": "Tiri in porta"}


def family(key):
    if key in ("home", "draw", "away"):
        return "1X2"
    if key == "btts":
        return "BTTS"
    if key.startswith("goals_"):
        return "Over/Under gol"
    if key.startswith("multigol"):
        return "Multigol"
    for kind in ("sot", "corners", "cards", "shots"):
        if f"{kind}_" in key:
            return FAMILY[kind]
    return "Gol squadra"


def shrunk(venue, counts, league):
    """Venue means (home_for, away_against, away_for, home_against) pulled towards league means."""
    nh, na = counts
    lh, la = league
    return ((venue[0] * nh + SHRINK * lh) / (nh + SHRINK), (venue[1] * na + SHRINK * lh) / (na + SHRINK),
            (venue[2] * na + SHRINK * la) / (na + SHRINK), (venue[3] * nh + SHRINK * la) / (nh + SHRINK))


def log_ratio(a, b):
    return math.log(max(a, 1e-3) / max(b, 1e-3))


def expected_v2(kind, main, cross, fair_1x2=None):
    """main/cross: (venue, counts, league) for the stat and its cross-signal. Returns (home, away) means."""
    model = PARAMS["count_models"][kind]
    v, c = shrunk(*main), shrunk(*cross)
    lg, clg = main[2], cross[2]
    strength = log_ratio(fair_1x2[0], fair_1x2[2]) if fair_1x2 else 0.0
    means = []
    for i, (own, opp) in enumerate(((0, 1), (2, 3))):
        x = [1.0, float(i == 0), log_ratio(v[own], lg[i]), log_ratio(v[opp], lg[i]),
             log_ratio(c[own], clg[i]), log_ratio(c[opp], clg[i]), strength if i == 0 else -strength]
        eta = math.log(lg[i]) + sum(b * xi for b, xi in zip(model["beta"], x))
        means.append(math.exp(min(eta, 5.0)))
    return means[0], means[1]


def expected_cards_v3(main, cross, fair_1x2, recent, progress):
    """Cards v3: v2 plus each club's cards over its last 10 games (own, and provoked in
    opponents), match balance from the price and season progress. recent: ((own, provoked)
    home, (own, provoked) away) means. Rolling re-test 2017-18..2026-27: better than v2 in all
    ten seasons; standings (rank, direct clash, relegation fight) added nothing and are left out.
    """
    model = PARAMS["count_models"]["cards_v3"]
    v, c = shrunk(*main), shrunk(*cross)
    lg, clg = main[2], cross[2]
    level = (lg[0] + lg[1]) / 2
    strength = log_ratio(fair_1x2[0], fair_1x2[2])
    balance = 1 - abs(fair_1x2[0] - fair_1x2[2])
    means = []
    for i, (own, opp) in enumerate(((0, 1), (2, 3))):
        mine, theirs = recent[i], recent[1 - i]
        x = [1.0, float(i == 0), log_ratio(v[own], lg[i]), log_ratio(v[opp], lg[i]),
             log_ratio(c[own], clg[i]), log_ratio(c[opp], clg[i]), strength if i == 0 else -strength,
             log_ratio(mine[0], level), log_ratio(theirs[1], level), balance, min(max(progress, 0.0), 1.0)]
        eta = math.log(lg[i]) + sum(b * xi for b, xi in zip(model["beta"], x))
        means.append(math.exp(min(eta, 5.0)))
    return means[0], means[1]


FORM_FIELDS = ("shots", "shots_on_target", "corners", "cards", "fouls")
FORM_GAMES, FORM_SHRINK = 15, 4


def expected_v4(kind, base, league, fair_1x2, over25, form):
    """Count model v4 (owner 2026-12-30): the v2/v3 mean corrected with the 1X2 and over 2.5 prices and both
    clubs' last 15 games, home and away, on five counts. base: (home, away) v2/v3 means; league: per-side
    means; form: {field: (home for, home against, away for, away against)} over the league's mean.
    Eight unseen seasons, 20,231 matches: gain in log loss over the league's mean, before -> after: corners
    0.0018 -> 0.0067, shots 0.0187 -> 0.0318, shots on target 0.0126 -> 0.0245, cards 0.0169 -> 0.0206; sides
    stated 70% landed 69.8-71.1%."""
    beta = PARAMS["count_v4"]["models"][kind]["beta"]
    strength = log_ratio(fair_1x2[0], fair_1x2[2])
    goals = math.log(over25 / (1 - over25)) - .05
    means = []
    for i in (0, 1):
        s = strength if i == 0 else -strength
        x = [1.0, 1.0 - i, math.log(base[i] / league[i]), s, s * s, goals, s * goals]
        for field in FORM_FIELDS:
            x += [math.log(max(form[field][2 * i], .1)), math.log(max(form[field][2 * (1 - i) + 1], .1))]
        x.append(math.log(league[i]))
        means.append(math.exp(min(sum(b * v for b, v in zip(beta, x)), 4.0)))
    return means[0], means[1]


def probabilities_v4(kind, mh, ma):
    model = PARAMS["count_v4"]["models"][kind]
    return markets.count_markets(kind, mh, ma, model["size"], model["total_size"])


def probabilities(kind, mh, ma, model=None):
    return markets.count_markets(kind, mh, ma, PARAMS["count_models"][model or kind]["size"])


def monotone(row):
    """Non-decreasing version of a decile table (pool adjacent violators, equal weights)."""
    stack = []
    for i, v in enumerate(row):
        if v is None:
            continue
        stack.append([v, 1, [i]])
        while len(stack) > 1 and stack[-2][0] > stack[-1][0]:
            v2, n2, i2 = stack.pop()
            v1, n1, i1 = stack.pop()
            stack.append([(v1 * n1 + v2 * n2) / (n1 + n2), n1 + n2, i1 + i2])
    out = list(row)
    for v, _, idx in stack:
        for i in idx:
            out[i] = v
    return out


_CURVES = {}
# Goal and 1X2 markets keep the price's own probability: no league decile table. Out of sample (six
# leagues 2017-18..2023-24, 14,674 matches, outside the tables' 2024-26 training) the tables made the
# de-margined price worse on 1X2 (Brier 0.57144 vs 0.57123) and on 29 of 30 goal markets (all goal
# keys 0.19975 vs 0.19940): they pull totals towards 50% where the price is already too timid (over
# 2.5 priced 69%, landed 71%). 1X2 outcomes were also calibrated one by one and summed 0.98-1.06; an
# away side priced 54.7% (landed 55.3%) read 58.2%. Count markets (corners, cards, shots) and cup
# tables, which calibrate a model's output, keep their tables.
MARKET_KEYS = ("home", "draw", "away")
PRICE_FAMILIES = ("1X2", "Over/Under gol", "BTTS", "Gol squadra", "Multigol")
# Families whose live recalibration was fitted on table-calibrated reads and now overshoots the price
# (2017-26, sides at 60-85%: over/under 75.2% shown for 74.2% landed, BTTS 68.7% for 64.0%, 1X2 +1 pt).
NO_RECAL = ("1X2", "Over/Under gol", "BTTS")


def calibrated(key, p, tables=None):
    """Calibrated probability: the decile table made monotone and read as a continuous curve.

    Each table value sits at its decile's centre and the curve is linear between them (flat
    beyond the outer centres); a decile without a value keeps the raw probability, as before.
    Ten-season league replay (2026-12-10, 15,465 matches outside the tables' training seasons):
    every market's Brier 0.2032 -> 0.2026, pick hit 62.9% -> 64.8% for 64.3% -> 65.1% stated,
    pick Brier gain 0.0508 -> 0.0543 (difference 95% CI +0.0008..+0.0062). The step version gave
    every probability of a decile the same value (six picks at 57% on one evening).
    """
    if tables is None and (family(key) in PRICE_FAMILIES or key.split("_")[0] in markets.TOTAL_RHO):
        return p  # Match totals of corners and shots: their tables were fitted before TOTAL_RHO.
    tables = tables if tables is not None else PARAMS["calibration"]
    row = tables.get(key)
    if not row or row[min(int(p * 10), 9)] is None:
        return p
    curve = _CURVES.get((id(tables), key))
    if curve is None or curve[0] is not row:
        mono = monotone(row)
        curve = _CURVES[(id(tables), key)] = (row, [((i + .5) / 10, v) for i, v in enumerate(mono) if v is not None])
    pts = curve[1]
    if p <= pts[0][0]:
        # Below the first centre the curve runs to (0, 0), not flat: flat, every 2% longshot read
        # 8.5% and the price check saw value at 21.0 (2026-12-14 audit).
        v = pts[0][1] * p / pts[0][0]
    elif p >= pts[-1][0]:
        x0, y0 = pts[-1]
        v = y0 + (1 - y0) * (p - x0) / (1 - x0)
    else:
        v = next(y0 + (y1 - y0) * (p - x0) / (x1 - x0)
                 for (x0, y0), (x1, y1) in zip(pts, pts[1:]) if x0 <= p <= x1)
    return min(max(v, 0.01), 0.99)


_RECAL_FILE = Path(__file__).resolve().parent / "ff_daily_recalibration.json"
# Live recalibration of the chosen pick (not a frozen parameter): on settled picks the engine was
# over-confident (72% expected, 68.5% hit on 806). Ranking is unchanged; only the probability of the
# picks shown (chosen and alternatives) is corrected, so price checks ask for higher odds.
RECALIBRATION = json.loads(_RECAL_FILE.read_text(encoding="utf-8")) if _RECAL_FILE.is_file() else None


def recalibrate(p, fam, recal=None):
    """Probability of a chosen side after the live recalibration: sigmoid(a + b*logit(p) + family shift)."""
    recal = RECALIBRATION if recal is None else recal
    if not recal:
        return p
    q = min(max(p, 1e-6), 1 - 1e-6)
    x = recal["a"] + recal["b"] * math.log(q / (1 - q)) + recal.get("family_shift", {}).get(fam, 0.0)
    return min(max(1 / (1 + math.exp(-x)), 0.01), 0.99)


# Weekly live auto-recalibration (owner 2026-12-21, ff_daily_autocal): a logit shift per family learned
# on the settled live picks, on top of the file above, and per-family pick thresholds. Loaded from the
# checkpoint at the start of each cycle; None (tests, a disabled switch) leaves everything as before.
AUTO = None


def auto_enabled(recal=None):
    recal = RECALIBRATION if recal is None else recal
    return bool(((recal or {}).get("auto") or {}).get("enabled", False))


def use_auto(value):
    """Install the live auto-recalibration (dict from ff_daily_autocal.load) or remove it (None)."""
    global AUTO
    ok = isinstance(value, dict) and isinstance(value.get("shift", {}), dict) and auto_enabled()
    AUTO = value if ok else None


def auto_shift(fam, auto=None):
    auto = AUTO if auto is None else auto
    try:
        return max(-0.5, min(0.5, float(((auto or {}).get("shift") or {}).get(fam, 0.0))))
    except (TypeError, ValueError):
        return 0.0


def auto_exempt(fam):
    """Families read from the price take no live shift (owner review 2026-12-29). Eleven seasons, 38,390
    matches: the de-margined price lands within about a point in every band, while the weekly shift moved
    it by up to two points on 50-90 picks. Shots, shots on target, corners and cards keep the shift."""
    return fam in PRICE_FAMILIES


def shown_probability(raw, fam, recal=None, auto=None, price_read=True):
    """Probability shown for a pick: file recalibration (not for price-read families), then, for the
    families the engine models itself, the live family shift. The tail rule spares price-read sides:
    straight wins at 84%+ landed 88.3% / 89.0% (2015-20 / 2020-27) where it showed 79%."""
    p = raw if (fam in NO_RECAL and price_read) else recalibrate(raw, fam, recal)
    s = 0.0 if auto_exempt(fam) else auto_shift(fam, auto)
    if s:
        q = min(max(p, 1e-6), 1 - 1e-6)
        p = min(max(1 / (1 + math.exp(-(math.log(q / (1 - q)) + s))), 0.01), 0.99)
    return p if price_read and fam in PRICE_FAMILIES else tail(p, recal)


def tail(p, recal=None):
    """Shown probability past the tail point rises slowly (owner review 2026-12-20, see the
    recalibration file): picks stated above 80% landed about 77%, whatever the family."""
    recal = RECALIBRATION if recal is None else recal
    rule = (recal or {}).get("adjusted_2026_12_20", {}).get("tail")
    if not rule or p <= rule["from"]:
        return p
    return rule["from"] + rule["slope"] * (p - rule["from"])


# Highest probability a pick may have. 0.75 until 2026-12-13; raised to 0.85 (owner): ten-season
# replay through choose(), 2017-22 / 2022-27: hit 65.6% / 65.7% -> 71.0% / 72.2%, gain over base
# rates 0.0500 / 0.0388 -> 0.0549 / 0.0463, return at average odds -2.2% / -2.0% -> -3.4% / -2.1%.
MAX_PICK = 0.85
# No bet (owner 2026-12-14): a pick under this probability stays on the page marked no bet and is not
# sent on Telegram. Ten seasons with choose(): it leaves out about 31% of the picks; the rest hit
# 74.9% / 77.0% (2017-22 / 2022-27) instead of 70.7% / 72.4%. Returns stay as the price allows: the
# picks left out were riskier, not miscalibrated. A weak favourite (<45%) or a model-market split
# of 10+ points did no better as a filter.
NO_BET = 0.68
# Per-family threshold (owner 2026-12-20). Team goals picks at 60-68% landed 75.0% for 64.0% stated
# (n=80, 2026-27 replay + live), as well as the 68%+ picks; 1X2 at 60-68% landed 65.4% for 64.2%,
# well under the 68%+ ones (76.7%), so it keeps 68%. Shots on target: too few picks left to move.
NO_BET_FAMILY = {"Gol squadra": 0.60}


def no_bet_threshold(family):
    auto = ((AUTO or {}).get("thresholds") or {}).get(family)
    if isinstance(auto, (int, float)) and 0.5 <= auto <= 0.8:
        return float(auto)
    return NO_BET_FAMILY.get(family, NO_BET)


def no_bet_thresholds():
    """Thresholds that differ from NO_BET, static and auto, for the page."""
    fams = set(NO_BET_FAMILY) | set(((AUTO or {}).get("thresholds") or {}))
    return {f: no_bet_threshold(f) for f in sorted(fams) if no_bet_threshold(f) != NO_BET}

# A straight 1, X or 2 is picked only from MIN_STRAIGHT up; below, the next read takes its place
# (a double chance, team goals...). Owner 2026-12-13: the threshold with the strongest return.
# Ten-season league replay, hit x fair odds: none 1.070, 58% 1.080, 62% 1.092, 65% 1.096,
# 68% 1.098, 72% 1.099 (fair odds). Rerun through choose() at real prices: hit 64.1% -> 65.2%,
# return at bet365 -2.9% -> -2.6%; see docs/daily_shadow.md.
MIN_STRAIGHT = 0.68
STRAIGHT = ("home", "draw", "away")
DERIVED_PRIOR = 20  # Pseudo-matches of the six-league mean behind a derived base rate.
DERIVED_MIN = 10


def derived_rates(scores):
    """Base rates for a competition the frozen parameters do not cover (Champions League...).

    Goal and 1X2 markets only, the ones a final score settles: each market's frequency in the
    competition's stored results, shrunk towards the mean of the six leagues' frozen rates with
    DERIVED_PRIOR pseudo-matches. Calibration and family reliability stay the leagues' ones.
    None with fewer than DERIVED_MIN results.
    """
    if len(scores) < DERIVED_MIN:
        return None
    leagues = list(PARAMS["base_rates"].values())
    keys = set.intersection(*(set(r) for r in leagues))
    seen = defaultdict(int)
    for s, t in scores:
        hit = markets.truth((s, t))
        hit.update(home=int(s > t), draw=int(s == t), away=int(s < t))
        for k, v in hit.items():
            seen[k] += v
    return {k: (seen[k] + DERIVED_PRIOR * sum(r[k] for r in leagues) / len(leagues)) / (len(scores) + DERIVED_PRIOR)
            for k in keys if k in seen}


# Serie B ranks markets with Serie A's base rates (owner 2026-12-14). Ten seasons of I2, 2017-22 /
# 2022-27, picks at 68%+: hit 77.3% / 76.5%, no bet 21% / 18%, bet365 return -2.6% / -3.9%; with
# Serie B's own rates (fitted 2017-22) 73.6% / 73.5%, no bet 39% / 35%, -2.2% / -7.5%.
RATES_AS = {"SB": "SA"}


def frozen_rates(competition):
    return PARAMS["base_rates"].get(RATES_AS.get(competition, competition))


def count_kind(key):
    """"corners", "cards", "shots" or "sot" for a count market key, else None."""
    return next((part for part in key.split("_")[:2] if part in markets.COUNT_LINES), None)


def calibrated_all(probs, calibration=None, direct=()):
    """Calibrated probability per market key; the three 1X2 outcomes always sum to one.

    direct: count kinds forecast by model v4, right as they are (the tables were fitted on v2)."""
    out = {k: p if count_kind(k) in direct else calibrated(k, p, calibration) for k, p in probs.items() if 0 < p < 1}
    if all(k in out for k in MARKET_KEYS):
        total = sum(out[k] for k in MARKET_KEYS)
        for k in MARKET_KEYS:
            out[k] /= total
    return out


LINE_GROUP = re.compile(r"^((?:home|away)_(?:sot_)?over|sot_over)_\d+\.5$")


def line_group(key):
    """Market group of a team-goals or shots-on-target line, or None (goal totals, 1X2...)."""
    m = LINE_GROUP.match(key or "")
    return m.group(1) if m else None


# The pick is the most probable read that is not obvious (owner 2026-12-30): at or above its family's threshold,
# above its base rate, and worth at least MIN_QUOTE (fair odds, and the bookmaker's when a feed quotes it).
# Before, the read furthest from the league's average was taken even under the threshold (97 of 225 live
# forecasts showed a "no bet" while an alternative was above it). Eleven seasons, goals and 1X2 markets,
# 2020-27: matches with a pick above the threshold 77% -> 98%, landed 76.4% -> 74.9% for 74.4% stated.
MIN_QUOTE = 1.30
# An edge above this is read as an error of the engine or of the feed, not as a bargain. A boosted-tree model on
# results, shots, corners, Elo and rest, tested on nine unseen seasons (audit/strategies_2026_12_29/edge.py): sides
# stated 74.1% and paid 10%+ above that landed 63.7%, close to the bookmaker's 61.0%.
MAX_EDGE = 0.10


def prudence_group(key):
    kind = count_kind(key)
    return family(key) if kind is None else ("team_" if key.startswith(("home_", "away_")) else "") + kind


def prudent(key, p):
    """Prudent probability of a side (owner 2026-12-30): the calculated one less what its market can be wrong by.

    What the page shows and the pick is ranked on. The calculated figure stays beside it and is the one scored:
    on past matches the prudent one is lower than what lands, by design."""
    group = PARAMS["prudence"]["groups"].get(prudence_group(key))
    if not group or not 0 < p < 1:
        return p
    at70 = .7 - group["points"] / 100
    shift = math.log(.7 / .3) - math.log(at70 / (1 - at70))
    return 1 / (1 + math.exp(-(math.log(p / (1 - p)) - shift)))


def shown(r, recalibration, price_read, direct):
    """Model v4 reads are shown as they are: the corrections below were learned on the older model."""
    return r["probability"] if count_kind(r["key"]) in direct else \
        shown_probability(r["probability"], r["family"], recalibration, price_read=price_read)


def playable(r, prices, recalibration, price_read, direct=()):
    """Prudent probability of a read that may be the pick, or None."""
    p = shown(r, recalibration, price_read, direct)
    quote = (prices or {}).get((r["key"], r["side"]))
    careful = prudent(r["key"], p)
    if (careful < no_bet_threshold(r["family"]) or r["probability"] < r["base_rate"]
            or (quote["odds"] if quote else 1 / p) < MIN_QUOTE  # Real odds when quoted, else the fair ones.
            or (r["key"] in STRAIGHT and r["side"] == "yes" and r["probability"] < MIN_STRAIGHT)):
        return None
    return careful


def min_odds(key, p):
    """Lowest odds worth taking: the value rule's margin on the calculated probability, or the prudent one's fair odds."""
    rule = PARAMS["value_rule"]
    return max((1 + rule["margin"]) / p, 1 / prudent(key, p), rule["min_odds"])


def pays(key, p, quote):
    """The quote pays the probability with the value rule's margin."""
    return bool(quote) and quote["odds"] >= min_odds(key, p) \
        and p * quote["odds"] - 1 <= MAX_EDGE


def choose(competition, probs, rates=None, calibration=None, recalibration=None, offered=None, prices=None, direct=()):
    """Rank markets for one match. probs: market key -> raw probability. None if nothing to rank.

    rates: base rates to use when the frozen parameters have none for the competition.
    calibration: decile tables replacing the leagues' ones (cup profile forecasts)."""
    rates = frozen_rates(competition) or rates
    if not rates:
        return None
    ranked = []
    cal = calibrated_all(probs, calibration, direct)
    for key, p in probs.items():
        if key not in rates or not 0 < p < 1:
            continue
        pc, base = cal[key], rates[key]
        fam = family(key)
        score = (pc - base) ** 2 * PARAMS["reliability"].get(fam, 0.0)
        yes = pc >= 0.5
        if fam == "Tiri":
            # Total shots are no longer picked (owner 2026-12-11): bookmakers offer one high line
            # (team 15.5-18.5) where the engine's lines stop at 13.5, and the engine runs about two
            # shots below this season's counts. Ten-season replay: hit 64.5% -> 64.1%, mean fair
            # odds 1.59 -> 1.67; shots on target, 1X2 and team goals take their place.
            continue
        if fam == "Cartellini":
            # Cards are no longer picked (owner 2026-12-13): ten seasons, picks landed 3-5 points
            # below their stated probability in both halves; without them hit 71.0% -> 71.1% and
            # 72.2% -> 72.4% (cap 85%), gain over base rates unchanged. Expected cards stay shown.
            continue
        if fam == "Angoli":
            # Corners are no longer picked (owner 2026-12-13): ten-season replay, picks landed 58.6%
            # for 62.1% stated; without them hit 65.25% -> 65.60% (2017-22) and 65.22% -> 65.65%
            # (2022-27), gain over base rates unchanged. Expected corners stay in the analysis.
            continue
        group = line_group(key)
        if offered and group in offered and key not in offered[group]:
            # The bookmaker lists this market but not this line (owner 2026-12-20): only playable
            # lines are picked. Without the bookmaker's lines the rule does nothing.
            continue
        if fam == "Tiri in porta" and yes and key.startswith(("home_", "away_")):
            # Team shots-on-target overs are no longer picked (owner 2026-12-20): bookmakers list the
            # team line one unit higher (engine over 4.5, book over 5.5). 2026-27 replay + live, 195
            # team overs at 68.1% stated landed 65.1% on the engine line but only 46.1% (over 4.5 -> 5.5)
            # and 57.8% (3.5 -> 4.5) on the playable one; none stayed at 68%+. Unders stay: at the
            # book's higher line they are easier (under 4.5 picks: 61.5% -> 84.6% as under 5.5).
            continue
        if not yes and "multigol" in key:
            # "Not 2-3 goals" is no bet anyone offers: a multigol is played only on its range
            # (owner 2026-12-10). Ten-season replay: 0.3% of picks, gain 0.0543 -> 0.0542.
            continue
        ranked.append({"key": key, "family": fam, "side": "yes" if yes else "no",
                       "probability": pc if yes else 1 - pc, "base_rate": base if yes else 1 - base,
                       "score": score})
    if not ranked:
        return None
    ranked.sort(key=lambda r: (-r["score"], r["key"]))
    # The pick is the best read whose side is at most MAX_PICK likely: an 86% "under 2.5" is too
    # obvious to play. Ten-season league replay: hit 61.9% at mean fair odds 1.58 (no cap: 68.8%
    # at 1.41), Brier gain over base rates still positive in 10 of 10 seasons.
    # "strong" still says how readable the match is: the best read, capped or not.
    readable = ranked[0]["score"] >= PARAMS["strong_score"]
    # A side stated below its own base rate is a read *against* it (1X at 54% where it usually
    # lands 72%): the pick skips it (owner approval 2026-12-10, docs/daily_shadow.md "Pick above
    # base rate"). Live: 31 such picks hit 45% for 55% stated. Without any, the rule is as before.
    ok = [r for r in ranked if not (r["key"] in STRAIGHT and r["side"] == "yes" and r["probability"] < MIN_STRAIGHT)]
    ok = ok or ranked
    best = next((r for r in ok if r["probability"] <= MAX_PICK and r["probability"] >= r["base_rate"]),
                next((r for r in ok if r["probability"] <= MAX_PICK), ok[0]))
    # First a read whose real price pays more than its probability, then the most probable one.
    good = [(pays(r["key"], shown(r, recalibration, calibration is None, direct), (prices or {}).get((r["key"], r["side"]))),
             p, r["score"], i) for i, r in enumerate(ranked)
            for p in [playable(r, prices, recalibration, calibration is None, direct)] if p is not None]
    if good:
        best = ranked[max(good)[3]]
    ranked.remove(best)
    # Alternatives read the same way as the pick: sides stated above their base rate first
    # ("12 67%" where 12 lands 79% is a read for the draw, not for 12).
    ranked = [best] + [r for r in ranked if r["probability"] >= r["base_rate"]] + \
        [r for r in ranked if r["probability"] < r["base_rate"]]
    # The cap and the ranking use the probability above; what is shown and priced is recalibrated.
    top = [dict(r) for r in ranked[:4]]
    for r in top:
        r["raw_probability"] = r["probability"]
        # A side read from the price keeps it (see NO_RECAL): Shin 1X2 prices at 60-90% landed within
        # a point (2017-26, 43,630 sides).
        r["probability"] = shown(r, recalibration, calibration is None, direct)
        r["prudent"] = prudent(r["key"], r["probability"])
    best = top[0]
    ranked[:4] = top
    # Calibrated probability of each side, for the price check of priced outcomes.
    sides = {}
    for key, pc in cal.items():
        sides[(key, "yes")], sides[(key, "no")] = pc, 1 - pc
    recal = RECALIBRATION if recalibration is None else recalibration
    return {"chosen": best, "strong": readable, "playable": bool(good),
            "alternatives": ranked[1:4], "threshold": PARAMS["strong_score"], "probabilities": sides,
            "recalibration": recal.get("version") if recal else None}


def patterns(fair_1x2, expected_goals, expected):
    """Pre-match match type, thresholds fixed on train (top or bottom fifth of expectations)."""
    th = PARAMS["patterns"]
    tags = []
    if fair_1x2:
        if abs(fair_1x2[0] - fair_1x2[2]) < 0.12:
            tags.append("balanced")
        if max(fair_1x2[0], fair_1x2[2]) >= 0.60:
            tags.append("clear_favourite")
    if expected_goals is not None:
        if expected_goals >= th["exp_goals"][1]:
            tags.append("open")
        if expected_goals <= th["exp_goals"][0]:
            tags.append("locked")
    cards = expected.get("cards")
    if cards:
        if sum(cards) >= th["exp_cards"][1]:
            tags.append("nervous")
        if sum(cards) <= th["exp_cards"][0]:
            tags.append("calm")
    fouls = expected.get("fouls")
    if fouls is not None and fouls >= th["exp_fouls"][1]:
        tags.append("foul_heavy")
    shots = expected.get("shots")
    if shots and abs(shots[0] / sum(shots) - 0.5) >= th["shot_dom"]:
        tags.append("shot_dominance")
    corners = expected.get("corners")
    if corners and sum(corners) >= th["exp_corners"][1]:
        tags.append("many_corners")
    return tags


PRIOR_NAME = {"shots_on_target": "sot"}


def prior(field):
    """Per-side league mean from train, used until a league has 20 settled matches."""
    return tuple(PARAMS["priors"][PRIOR_NAME.get(field, field)])


def price_check(ranked, prices):
    """Is the forecast worth its price? prices: (key, side) -> {"odds", "bookmaker", "provider"}.

    A price is worth playing only if odds >= fair odds x (1 + margin) and odds >= the floor:
    the forecast must pay more than its risk, with a safety margin for model error.
    1X2, double chance, over/under 1.5-3.5 and BTTS can have prices; other markets get the minimum
    odds to look for and no play.
    """
    chosen = ranked["chosen"]

    def judge(key, side, p):
        fair_odds = 1 / p
        need = min_odds(key, p)
        quote = prices.get((key, side))
        out = {"key": key, "side": side, "probability": p, "fair_odds": fair_odds, "min_odds": need}
        if quote is None:
            return {**out, "verdict": "no_price"}
        edge = p * quote["odds"] - 1
        return {**out, "odds": quote["odds"], "bookmaker": quote["bookmaker"], "provider": quote["provider"],
                "edge": edge, "verdict": "play" if quote["odds"] >= need else "no_value"}

    main = judge(chosen["key"], chosen["side"], chosen["probability"])
    # A priced outcome the forecast rates above its price, even if it is not the chosen market.
    best = None
    for (key, side), quote in sorted(prices.items()):
        p = ranked["probabilities"].get((key, side))
        if p is None or (key, side) == (chosen["key"], chosen["side"]):
            continue
        cand = judge(key, side, p)
        if cand["verdict"] == "play" and (best is None or cand["edge"] > best["edge"]):
            best = cand
    return {**main, "value_alternative": best}
