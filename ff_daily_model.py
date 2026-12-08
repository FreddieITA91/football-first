"""Private shadow candidate forecasts; never modifies frozen FF-P0."""
from collections import defaultdict
from datetime import timedelta
import math
from statistics import mean, median

from ff_model import probabilities
import ff_daily_markets as markets
import ff_strength

OUTCOMES = ("home", "draw", "away")
PROFILES = ("base", "xg", "market", "combined", "strength", "blend")
# Tuned on the full 2025-26 season of six leagues (2058 matches; decay per day,
# prior weight in matches, Dixon-Coles rho), then tested once on 2026-27:
# strength Brier 0.609 -> 0.604 on 432 matches. Not refitted on later outcomes.
STRENGTH = {"decay": 0.01, "prior": 4.0, "rho": -0.05}
KEYS = OUTCOMES + ("total_ge_3", "both_score")
MARGIN = (-0.02, 0.25)
GOAL_SOURCE = "market_implied"  # Score matrix for goal markets when a price exists; see docs.  # Accepted bookmaker overround; exchanges sit near zero.
COMPETITIONS = ("PL", "PD", "SA", "BL1", "FL1", "CL", "EL", "ECL", "DED", "PPL", "ELC", "WC", "EC")


def bounded_number(x, low, high):
    return type(x) in (int, float) and math.isfinite(x) and low <= x <= high


def fit(rows, fixture, now, field, stamp, window=8):
    """Same competition and season; only previous verified venue results."""
    pools = []
    min_n = 3
    for club, side in ((fixture["home"], "home"), (fixture["away"], "away")):
        pool = sorted((r for r in rows if r["competition"] == fixture["competition"]
                       and r["season"] == fixture["season"] and r[side] == club
                       and stamp(r["final_at"]) < now and stamp(r["observed_at"]) <= now
                       and r["match_id"] != fixture["match_id"]),
                      key=lambda row: stamp(row["final_at"]), reverse=True)[:window]
        pools.append(pool)
    if any(len(pool) < min_n for pool in pools):
        return None
    if field == "score":
        vectors = [[r["score"] for r in pool] for pool in pools]
    else:
        by_provider = []
        for pool in pools:
            values = defaultdict(list)
            for row in pool:
                for metrics in row.get("tactical", []):
                    if field in metrics["metrics"] and stamp(metrics["observed_at"]) <= now:
                        values[metrics["provider"]].append(metrics["metrics"][field])
            by_provider.append(values)
        names = set(by_provider[0]) & set(by_provider[1])
        providers = sorted(names, key=lambda p: (-min(len(s[p]) for s in by_provider), p))
        if not providers:
            return None
        name = providers[0]
        vectors = [p[name] for p in by_provider]
        if any(len(p) < min_n for p in vectors):
            return None
    h, a = [[mean(axis) for axis in zip(*pool)] for pool in vectors]
    return (h[0], a[0], a[1], h[1]), [len(pool) for pool in vectors], name if field != "score" else None


def strength(rows, fixture, now, stamp):
    """Attack/defence challenger from all same-competition, same-season results."""
    sample = [(r["home"], r["away"], r["score"][0], r["score"][1],
               (now-stamp(r["final_at"])).total_seconds()/86400) for r in rows
              if r["competition"] == fixture["competition"] and r["season"] == fixture["season"]
              and stamp(r["final_at"]) < now and stamp(r["observed_at"]) <= now
              and r["match_id"] != fixture["match_id"]]
    if len(sample) < 20:
        return None
    params = ff_strength.fit(sample, 0, decay=STRENGTH["decay"], prior=STRENGTH["prior"])
    return ff_strength.probabilities(params, fixture["home"], fixture["away"], STRENGTH["rho"])


def market(rows, fixture, now, stamp):
    """Consensus de-margined 1X2 from one feed: median over books of each book's latest quote.

    Needs two books quoted in the last six hours. Movement is the median change of
    books seen at least twice, 30 minutes apart; zero when no book moved or was re-seen.
    """
    quotes = defaultdict(dict)
    for r in rows:
        at = stamp(r["observed_at"])
        if (r["match_id"] != fixture["match_id"] or r.get("market", "1X2_FT") != "1X2_FT"
                or not now - timedelta(hours=36) <= at <= now):
            continue
        prices = r["decimal"]
        if not isinstance(prices, list) or len(prices) != 3 or not all(bounded_number(p, 1.01, 1000) for p in prices):
            continue
        implied = [1 / x for x in prices]
        if not MARGIN[0] <= sum(implied) - 1 <= MARGIN[1]:
            continue  # Typical 1X2 overround is 2-12%; outside this the quote is broken.
        scaled = tuple(x / sum(implied) for x in implied)
        entries = quotes[(r["provider"], r["bookmaker"])]
        if at in entries and entries[at] != scaled:
            entries[at] = None  # Conflict at same timestamp, not a movement.
        else:
            entries[at] = scaled
    by_provider = defaultdict(dict)
    for (provider, book), times in quotes.items():
        by_provider[provider][book] = times
    choices = []
    for provider, books in sorted(by_provider.items()):
        latest, moves = [], []
        for times in books.values():
            if any(p is None for p in times.values()):
                continue
            start, end = min(times), max(times)
            if now - end > timedelta(hours=6):
                continue
            latest.append(times[end])
            if end - start >= timedelta(minutes=30):
                moves.append((times[start], times[end]))
        if len(latest) >= 2:
            choices.append((len(latest), provider, latest, moves))
    if not choices:
        return None
    count, provider, latest, moves = max(choices, key=lambda c: (c[0], c[1]))
    current = [median([q[i] for q in latest]) for i in range(3)]
    current = [v / sum(current) for v in current]
    movement = [0.0, 0.0, 0.0]
    if len(moves) >= 2:
        end = [median([e[i] for _, e in moves]) for i in range(3)]
        before = [median([b[i] for b, _ in moves]) for i in range(3)]
        end, before = ([v / sum(x) for v in x] for x in (end, before))
        movement = [e - b for e, b in zip(end, before)]
    return provider, current, movement, count


def market_total(rows, fixture, now, stamp):
    """De-margined over-2.5 probability: median over books of each book's latest quote.

    Same rules as the 1X2 consensus: one feed, at least two books quoted in the
    last six hours, overround within MARGIN. Season 2026-27: market 0.236 vs
    model 0.242 Brier on over 2.5.
    """
    books = defaultdict(dict)
    for r in rows:
        at = stamp(r["observed_at"])
        prices = r["decimal"]
        if (r["match_id"] != fixture["match_id"] or r.get("market") != "OU25_FT"
                or not now - timedelta(hours=6) <= at <= now or not isinstance(prices, list) or len(prices) != 2
                or not all(bounded_number(p, 1.01, 1000) for p in prices)):
            continue
        implied = [1 / x for x in prices]
        if not MARGIN[0] <= sum(implied) - 1 <= MARGIN[1]:
            continue
        over = implied[0] / sum(implied)
        times = books[(r["provider"], r["bookmaker"])]
        times[at] = None if at in times and times[at] != over else over
    by_provider = defaultdict(list)
    for (provider, _), times in books.items():
        latest = times[max(times)]
        if latest is not None:
            by_provider[provider].append(latest)
    choices = [(len(v), p, v) for p, v in by_provider.items() if len(v) >= 2]
    if not choices:
        return None
    return median(max(choices)[2])


def league_rates(rows, fixture, now, stamp):
    """Season-to-date over-2.5 and both-score rates, add-one smoothed (0.5 with no history)."""
    seen = [r["score"] for r in rows if r["competition"] == fixture["competition"]
            and r["season"] == fixture["season"] and stamp(r["final_at"]) < now
            and stamp(r["observed_at"]) <= now and r["match_id"] != fixture["match_id"]]
    n = len(seen)
    return ((sum(a + b >= 3 for a, b in seen) + 1) / (n + 2),
            (sum(a > 0 and b > 0 for a, b in seen) + 1) / (n + 2))


def league_counts(rows, fixture, now, stamp, field):
    """Season-to-date per-side means of a post-match count, from verified results."""
    seen = []
    for r in rows:
        if (r["competition"] != fixture["competition"] or r["season"] != fixture["season"]
                or not stamp(r["final_at"]) < now or not stamp(r["observed_at"]) <= now
                or r["match_id"] == fixture["match_id"]):
            continue
        values = [m["metrics"][field] for m in r.get("tactical", [])
                  if field in m["metrics"] and stamp(m["observed_at"]) <= now]
        if values:
            seen.append(values[0])
    if len(seen) < 20:
        return markets.COUNT_MODEL[field]["prior"], len(seen)
    return (mean(v[0] for v in seen), mean(v[1] for v in seen)), len(seen)


def secondary(fixture, history, now, stamp, matrix, source):
    """Goal lines, multigol, team goals, BTTS, corners and cards for one fixture."""
    goals = markets.goal_markets(matrix)
    out = {"goals_source": source, "goals": {k: v for k, v in goals.items() if k not in OUTCOMES}}
    for field in ("corners", "cards"):
        venue = fit(history, fixture, now, field, stamp)
        if venue is None:
            out[field] = None
            continue
        values, counts, provider = venue
        league, league_n = league_counts(history, fixture, now, stamp, field)
        mh, ma = markets.expected_counts(values, league, field)
        out[field] = {"provider": provider, "venue_counts": counts, "league_matches": league_n,
                      "expected": [mh, ma], "probabilities": markets.count_markets(field, mh, ma)}
    return out


def market_only(fixture, history, prices, odds, now, stamp):
    """Too little venue history for any model, but a priced market: forecast from the price.

    Season replays: 358 of 790 matches (2026-27) lacked history; on them the
    de-margined market scored Brier 0.575 (uniform 0.667). Totals use league rates.
    """
    provider, normalized, movement, books = prices
    over, both = league_rates(history, fixture, now, stamp)
    priced = market_total(odds, fixture, now, stamp)
    over = over if priced is None else priced
    implied = markets.score_matrix(*markets.implied_rates(normalized[0], normalized[2], priced), STRENGTH["rho"])
    extra = secondary(fixture, history, now, stamp, implied, "market_implied")
    return {"profiles": {"market_only": {**{k: normalized[i] for i, k in enumerate(OUTCOMES)},
                                         "total_ge_3": over, "both_score": both}},
            "markets": extra,
            "venue_counts": None, "team_profile": None, "xg": None,
            "market": {"provider": provider, "books": books, "fair_1x2": normalized, "movement": movement},
            "diagnostics": {}, "tactical_context": {}, "news_context": [], "news_changes_probability": False}


def forecast(fixture, history, odds, signals, now, stamp):
    score_fit = fit(history, fixture, now, "score", stamp)
    if score_fit is None:
        prices = market(odds, fixture, now, stamp)
        return market_only(fixture, history, prices, odds, now, stamp) if prices else None
    goals, counts, _ = score_fit
    forms = {"base": probabilities(*goals)}
    xg = fit(history, fixture, now, "xg", stamp)
    if xg:
        estimates, xg_counts, provider = xg
        forms["xg"] = probabilities(*(a * .65 + b * .35 for a, b in zip(goals, estimates)))
    prices = market(odds, fixture, now, stamp)
    profiles = {name: {**{k: p[k] for k in OUTCOMES}, "total_ge_3": p["total_ge_3"],
                       "both_score": p["both_score"]} for name, p in forms.items()}
    # Diagnostic-only version from the archived Bundesliga replay.
    # It is intentionally not an automatic promotion candidate in PROFILES.
    if fixture["competition"] == "BL1":
        long_form = fit(history, fixture, now, "score", stamp, window=17)
        if long_form:
            p = probabilities(*long_form[0])
            profiles["season_1x2"] = {**profiles["base"], **{k: p[k] for k in OUTCOMES}}
        # Rates fixed from the replay's 750 earlier matches, add-one smoothing.
        profiles["bl1_frequency_goals"] = {**profiles["base"], "total_ge_3":467/752,
                                           "both_score":433/752}
    team = strength(history, fixture, now, stamp)
    if team:
        profiles["strength"] = {k: team[k] for k in KEYS}
        profiles["blend"] = {k: (profiles["base"][k]+team[k])/2 for k in KEYS}
    model = profiles.get("blend", profiles["base"])
    diagnostics = {}
    if team:
        # Agreement of the two independent models: 1 minus total variation distance on 1X2.
        diagnostics["model_agreement"] = 1 - sum(abs(profiles["base"][k] - team[k]) for k in OUTCOMES) / 2
    if prices:
        provider_market, normalized, movement, books = prices
        # Season replay 2026-27 (429 matches): de-margined consensus beat every model
        # (Brier 0.581 vs 0.607 for blend). Market is the challenger; combined keeps
        # a small model share for the challenger rule to judge.
        profiles["market"] = {**profiles["base"], **{k: normalized[i] for i, k in enumerate(OUTCOMES)}}
        profiles["combined"] = {**model, **{k: .8 * normalized[i] + .2 * model[k] for i, k in enumerate(OUTCOMES)}}
        total = market_total(odds, fixture, now, stamp)
        if total is not None:
            profiles["market"]["total_ge_3"] = total
            profiles["combined"]["total_ge_3"] = .8 * total + .2 * model["total_ge_3"]
            diagnostics["over25_market"] = total
        diagnostics["value_rating"] = {k: model[k] - normalized[i] for i, k in enumerate(OUTCOMES)}
    base_matrix = markets.score_matrix(forms["base"]["lambda_home"], forms["base"]["lambda_away"], 0.0)
    if prices and GOAL_SOURCE == "market_implied":
        matrix, source = markets.score_matrix(*markets.implied_rates(normalized[0], normalized[2], total),
                                              STRENGTH["rho"]), "market_implied"
    elif team:
        matrix, source = markets.mix(base_matrix, markets.score_matrix(
            team["lambda_home"], team["lambda_away"], STRENGTH["rho"])), "blend"
    else:
        matrix, source = base_matrix, "base"
    extra = secondary(fixture, history, now, stamp, matrix, source)
    tactical = {}
    for metric in ("shots", "shots_on_target", "corners", "possession_pct", "pressures"):
        sample = fit(history, fixture, now, metric, stamp)
        if sample:
            values, sample_counts, metric_provider = sample
            tactical[metric] = {"provider":metric_provider,"venue_counts":sample_counts,
                                "home_for":values[0],"home_against":values[3],
                                "away_for":values[2],"away_against":values[1]}
    info = [r for r in sorted(signals, key=lambda x:x["observed_at"]) if r["match_id"] == fixture["match_id"]
            and now - timedelta(days=7) <= stamp(r["observed_at"]) <= now][-12:]
    return {"profiles": profiles, "venue_counts": counts,
            "team_profile": {"home_goals_for": goals[0], "home_goals_against": goals[3],
                             "away_goals_for": goals[2], "away_goals_against": goals[1]},
            "xg": {"provider": provider, "venue_counts": xg_counts,
                   "home_xg_for": estimates[0], "home_xg_against": estimates[3],
                   "away_xg_for": estimates[2], "away_xg_against": estimates[1]} if xg else None,
            "market": {"provider": provider_market, "books": books, "fair_1x2": normalized,
                       "movement": movement} if prices else None,
            "diagnostics": diagnostics, "markets": extra,
            "tactical_context":tactical,"news_context": info, "news_changes_probability": False}
