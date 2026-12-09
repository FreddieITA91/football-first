"""Cup profile: a European cup match read from each club's domestic league form.

A cup competition (Champions League, Europa League, Conference League) has too few
same-competition results for the venue model, so the engine used only the price. This
profile rates each club on its own league: goals scored and conceded per game over the
last 365 days, relative to its league's mean and pulled towards it with K pseudo-games,
and puts the leagues on one scale with a frozen league strength.

Frozen parameters: Poisson regression on CL and EL matches 2017-18..2025-26 (openfootball
results, 2,062 matches) with domestic form from football-data.co.uk. Leagues the engine
does not store (Turkey, Belgium, Scotland, Greece...) were fitted as "other", like in use.
Rolling test 2019-20..2025-26 (1,812 matches, each season fitted on the earlier ones):
1X2 log loss 0.952 against 1.023 for ratings from cup results alone (paired bootstrap
95% CI of the gain 0.044-0.098) and 1.048 for constant rates; better in 6 of 7 seasons.
Goal totals: no reliable gain over constant rates (over 2.5 Brier 0.2433 vs 0.2446).
Not tested against bookmaker prices: no cup odds history was available. So where a price
exists the market stays the forecast and this profile is only recorded as a challenger.
"""
import math
from datetime import timedelta

import ff_daily_markets as markets

CUPS = ("CL", "EL", "ECL")
WINDOW_DAYS = 365
K = 6
MIN_GAMES = 5
PARAMS = {"mu": 0.1727, "home": 0.2392, "attack": 0.8394, "defence": 0.5899,
          "league": {"PL": 0.4185, "BL1": 0.2869, "PD": 0.2761, "SA": 0.2455, "FL1": 0.182,
                     "DED": 0.0262, "PPL": 0.0097}}
OTHER = 0.0


def domestic(history, team, now, stamp):
    """(league, log attack ratio, log defence ratio, games) from the club's league over the window."""
    start = now - timedelta(days=WINDOW_DAYS)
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
    lh = math.exp(p["mu"] + p["home"] + p["attack"] * attack(home) + p["defence"] * defence(away)
                  + level(home) - level(away))
    la = math.exp(p["mu"] + p["attack"] * attack(away) + p["defence"] * defence(home) + level(away) - level(home))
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
