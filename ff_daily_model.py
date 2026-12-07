"""Private shadow candidate forecasts; never modifies frozen FF-P0."""
from collections import defaultdict
from datetime import timedelta
import math
from statistics import mean, median

from ff_model import probabilities
import ff_strength

OUTCOMES = ("home", "draw", "away")
PROFILES = ("base", "xg", "market", "combined", "strength", "blend")
# Fixed before evaluation on Sep-Oct 2026 replays of six leagues (decay per day,
# prior weight in matches, Dixon-Coles rho). Not refitted on later outcomes.
STRENGTH = {"decay": 0.03, "prior": 2.0, "rho": -0.1}
KEYS = OUTCOMES + ("total_ge_3", "both_score")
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
    quotes = defaultdict(dict)
    for r in rows:
        at = stamp(r["observed_at"])
        if r["match_id"] != fixture["match_id"] or not now - timedelta(hours=36) <= at <= now:
            continue
        prices = r["decimal"]
        if not isinstance(prices, list) or len(prices) != 3 or not all(bounded_number(p, 1.01, 1000) for p in prices):
            continue
        implied = [1 / x for x in prices]
        scaled = tuple(x / sum(implied) for x in implied)
        entries = quotes[(r["provider"], r["bookmaker"])]
        if at in entries and entries[at] != scaled:
            entries[at] = None  # Conflict at same timestamp, not a movement.
        else:
            entries[at] = scaled
    pairs = []
    by_provider = defaultdict(dict)
    for (provider, book), times in quotes.items():
        by_provider[provider][book] = times
    # Books in a single feed, with comparable variance and timestamps.
    for provider, books in sorted(by_provider.items()):
        candidates = []
        for times in books.values():
            if any(p is None for p in times.values()) or len(times) < 2:
                continue
            start, end = min(times), max(times)
            if end - start >= timedelta(minutes=30) and now - end <= timedelta(hours=6):
                candidates.append((times[start], times[end]))
        if len(candidates) >= 2:
            pairs.append((provider, candidates))
    if not pairs:
        return None
    provider, values = max(pairs, key=lambda pair: len(pair[1]))
    current = [median([end[i] for _, end in values]) for i in range(3)]
    before = [median([start[i] for start, _ in values]) for i in range(3)]
    current, before = ([v / sum(values) for v in values] for values in (current, before))
    return provider, current, [v - b for v, b in zip(current, before)], len(values)


def forecast(fixture, history, odds, signals, now, stamp):
    score_fit = fit(history, fixture, now, "score", stamp)
    if score_fit is None:
        return None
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
    if prices:
        provider_market, normalized, movement, books = prices
        for anchor, name in (("base", "market"), ("xg", "combined")):
            if anchor not in profiles:
                continue
            p = profiles[anchor]
            direction = [v + .25 * d for v, d in zip(normalized, movement)]
            direction = [max(.001, v) for v in direction]
            direction = [v / sum(direction) for v in direction]
            profiles[name] = {**p, **{k: .8 * p[k] + .2 * direction[i] for i, k in enumerate(OUTCOMES)}}
    team = strength(history, fixture, now, stamp)
    if team:
        profiles["strength"] = {k: team[k] for k in KEYS}
        profiles["blend"] = {k: (profiles["base"][k]+team[k])/2 for k in KEYS}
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
            "tactical_context":tactical,"news_context": info, "news_changes_probability": False}
