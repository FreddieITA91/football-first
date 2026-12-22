"""Cup profile: a European cup match read from each club's domestic league form.

A cup competition (Champions League, Europa League, Conference League) has too few
same-competition results for the venue model, so the engine used only the price. This
profile rates each club on its own league in the current season (from 1 July): goals
scored and conceded per game relative to the league's mean, pulled towards it with K
pseudo-games, and puts the leagues on one scale with a frozen league strength.

Frozen parameters (ff_daily_cup.json): Poisson regression on CL and EL matches
2017-18..2025-26 (openfootball results, 2,062 matches) with league form from
football-data.co.uk. Leagues the engine does not store (Turkey, Belgium, Scotland,
Greece...) were fitted as "other", like in use. Rolling test 2019-20..2025-26 (1,812
matches, each season fitted on the earlier ones): 1X2 log loss 0.956 against 1.023 for
ratings from cup results alone and 1.048 for constant rates. Tuning (window 240-540 days,
current season, K 3-15, minimum games) moved log loss by less than 0.015; a 5-game
minimum hurt early in the season, so a club counts from its first league game.
Goal totals: no reliable gain over constant rates; BTTS is not separated at all.
Not tested against bookmaker prices: no cup odds history was available. So where a price
exists the market stays the forecast and this profile is only recorded as a challenger.

CALIBRATION: decile tables for the market choice when the cup profile is the forecast.
Market-choice replay on the same matches: hit 69.3% for a mean stated probability of
71.7% (league tables: 69.7% for 75.6%), Brier gain over base rates 0.031 vs 0.028, better
in 5 of 6 seasons; strong reads hit 75.1% for 79.3% stated.
"""
import json
import math
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import ff_daily_markets as markets

FROZEN = json.loads((Path(__file__).resolve().parent / "ff_daily_cup.json").read_text(encoding="utf-8"))
CUPS = ("CL", "EL", "ECL", "CI", "FAC", "FLC", "CDR", "DFB", "CDF", "TDP", "TDL", "SCI")
K = FROZEN["k"]
MIN_GAMES = 1
PARAMS = FROZEN["params"]
CALIBRATION = FROZEN["calibration"]
OTHER = 0.0
ROME = ZoneInfo("Europe/Rome")


def season_start(now):
    local = now.astimezone(ROME)
    return datetime(local.year if local.month >= 7 else local.year - 1, 7, 1, tzinfo=ROME)


def domestic(history, team, now, stamp):
    """(league, log attack ratio, log defence ratio, games) from the club's league this season."""
    start = season_start(now)
    recent = [r for r in history if r["competition"] in PARAMS["league"]
              and start <= stamp(r["final_at"]) < now and stamp(r["observed_at"]) <= now]
    games = {}
    for r in recent:
        for side in ("home", "away"):
            if r[side] == team:
                games.setdefault(r["competition"], []).append(r if side == "home" else
                                                              {**r, "score": [r["score"][1], r["score"][0]]})
    if not games:
        return None, 0.0, 0.0, 0
    league = max(sorted(games), key=lambda c: len(games[c]))
    own = games[league]
    pool = [r for r in recent if r["competition"] == league]
    mean = sum(r["score"][0] + r["score"][1] for r in pool) / (2 * len(pool))
    n = len(own)
    scored = sum(r["score"][0] for r in own)
    conceded = sum(r["score"][1] for r in own)
    return (league, math.log((scored + K * mean) / (n + K) / mean),
            math.log((conceded + K * mean) / (n + K) / mean), n)


def profile(history, fixture, now, stamp):
    """Cup profile for one fixture, or None outside cups or when neither club has a league form."""
    if fixture["competition"] not in CUPS:
        return None
    home = domestic(history, fixture["home"], now, stamp)
    away = domestic(history, fixture["away"], now, stamp)
    if home[3] < MIN_GAMES and away[3] < MIN_GAMES:
        return None
    p = PARAMS
    level = lambda d: p["league"].get(d[0], OTHER) if d[3] >= MIN_GAMES else OTHER
    attack = lambda d: d[1] if d[3] >= MIN_GAMES else 0.0
    defence = lambda d: d[2] if d[3] >= MIN_GAMES else 0.0
    # Neutral ground (Supercoppa abroad): the home term is shared, so the expected total stays the same.
    edge_h, edge_a = (p["home"] / 2, p["home"] / 2) if fixture.get("neutral") is True else (p["home"], 0.0)
    lh = math.exp(p["mu"] + edge_h + p["attack"] * attack(home) + p["defence"] * defence(away)
                  + level(home) - level(away))
    la = math.exp(p["mu"] + edge_a + p["attack"] * attack(away) + p["defence"] * defence(home) + level(away) - level(home))
    matrix = markets.score_matrix(lh, la, 0.0)
    out = {"home": 0.0, "draw": 0.0, "away": 0.0, "total_ge_3": 0.0, "both_score": 0.0}
    for x, row in enumerate(matrix):
        for y, q in enumerate(row):
            out["home" if x > y else "draw" if x == y else "away"] += q
            out["total_ge_3"] += q * (x + y >= 3)
            out["both_score"] += q * (x > 0 and y > 0)
    return {**out, "lambda_home": lh, "lambda_away": la, "matrix": matrix,
            "leagues": [home[0] if home[3] >= MIN_GAMES else None, away[0] if away[3] >= MIN_GAMES else None],
            "league_games": [home[3], away[3]]}


# ------------------------------------------------------------------ cross-league Elo challenger
# Bzzoiro's global club rating (an Elo over ~420,000 club results, one scale for every league;
# home advantage 65 points). Its history is not available on the free plan, so it could not be
# replayed: it runs as a challenger profile only, scored live against the price and the cup
# profile (owner request 2026-12-10). Set by ff_daily.run from bsd-state.json.
RATINGS = {}
ELO_HOME = 65.0
CUP_TOTAL = 2.75  # Goals per match before the competition has its own results.


def load_ratings(folder):
    """{club id used in fixtures: (rating, observed_at)} from the BSD state, {} when absent."""
    try:
        state = json.loads((folder / "bsd-state.json").read_text(encoding="utf-8"))
        ratings = (state.get("global") or {}).get("ratings") or {}
        ids = state.get("cup_ids") or {}
        return {ids.get(team, f"bsd-{team}"): (float(v[0]), v[1]) for team, v in ratings.items()}
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return {}


def split_total(total, expected):
    """Home and away goal rates with the given total whose Poisson score gives the Elo expected score."""
    lo, hi = 0.02, 0.98
    for _ in range(40):
        share = (lo + hi) / 2
        m = markets.score_matrix(total * share, total * (1 - share), 0.0)
        e = sum(q * (1.0 if x > y else 0.5 if x == y else 0.0) for x, row in enumerate(m) for y, q in enumerate(row))
        lo, hi = (share, hi) if e < expected else (lo, share)
    share = (lo + hi) / 2
    return total * share, total * (1 - share)


def elo_profile(history, fixture, now, stamp):
    """1X2 and goal probabilities from the two clubs' global ratings, or None."""
    if fixture["competition"] not in CUPS:
        return None
    rh, ra = RATINGS.get(fixture["home"]), RATINGS.get(fixture["away"])
    if not rh or not ra or stamp(rh[1]) > now or stamp(ra[1]) > now:
        return None
    gap = rh[0] + (0.0 if fixture.get("neutral") is True else ELO_HOME) - ra[0]
    expected = 1 / (1 + 10 ** (-gap / 400))
    own = [r["score"] for r in history if r["competition"] == fixture["competition"]
           and stamp(r["final_at"]) < now and stamp(r["observed_at"]) <= now][-300:]
    total = (sum(a + b for a, b in own) + 20 * CUP_TOTAL) / (len(own) + 20)
    lh, la = split_total(total, expected)
    matrix = markets.score_matrix(lh, la, 0.0)
    out = {"home": 0.0, "draw": 0.0, "away": 0.0, "total_ge_3": 0.0, "both_score": 0.0}
    for x, row in enumerate(matrix):
        for y, q in enumerate(row):
            out["home" if x > y else "draw" if x == y else "away"] += q
            out["total_ge_3"] += q * (x + y >= 3)
            out["both_score"] += q * (x > 0 and y > 0)
    return {**out, "gap": round(gap, 1), "expected": round(expected, 4), "lambda_home": lh, "lambda_away": la}


def load_absences(folder):
    """Absence index per match from the BSD state (ff_daily_bsd.weigh_absences), {} when absent."""
    try:
        state = json.loads((folder / "bsd-state.json").read_text(encoding="utf-8"))
        index = state.get("absence_index") or {}
        return {k: v for k, v in index.items() if isinstance(v, dict) and isinstance(v.get("at"), str)}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}
