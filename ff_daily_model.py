"""Private shadow candidate forecasts; never modifies frozen FF-P0."""
from collections import defaultdict
from datetime import timedelta
import math
import re
from statistics import mean, median

from ff_model import probabilities
import ff_daily_cup as cup
import ff_daily_markets as markets
import ff_daily_select as select
import ff_strength

OUTCOMES = ("home", "draw", "away")
PROFILES = ("base", "xg", "market", "combined", "strength", "blend")
# Tuned on the full 2025-26 season of six leagues (2058 matches; decay per day,
# prior weight in matches, Dixon-Coles rho), then tested once on 2026-27:
# strength Brier 0.609 -> 0.604 on 432 matches. Not refitted on later outcomes.
STRENGTH = {"decay": 0.01, "prior": 4.0, "rho": -0.05}
# Dixon-Coles rho of the score matrix read from the price (owner 2026-12-21). Bet365 1X2 + over 2.5, 8 leagues:
# summed Brier of 20 goal and combo events 3.98849 -> 3.98802 (2015-19, where it was chosen among -0.05, -0.10,
# -0.15, -0.20) and 3.99066 -> 3.98998 (2020-26); the draw read 24.7% for 26.3% landed, now 25.7%.
MARKET_RHO = -0.10
KEYS = OUTCOMES + ("total_ge_3", "both_score")
MARGIN = (-0.02, 0.25)
# Feeds that publish one averaged price over many bookmakers: one such quote stands
# for the two-book minimum, but it is not a price anyone can take.
CONSENSUS = {"bsd-consensus"}
# Betting exchanges and their commission on net winnings: a quoted 1.84 pays 1 + 0.84 x 0.95.
# Before 2026-12-14 exchange quotes were compared as bookmaker prices (gross of commission).
EXCHANGES = {"bfe": 0.05}


def net_odds(book, price):
    """Decimal price a bettor actually gets: exchange quotes net of commission."""
    c = EXCHANGES.get(book)
    return price if c is None else 1 + (price - 1) * (1 - c)


def shin(prices):
    """Shin de-margined probabilities of one book's quote (proportional when the overround is ~0 or below).

    Out of sample on bet365, six leagues 2017-18..2023-24 (14,674 matches): Brier 0.57109 vs 0.57123
    proportional, log loss 0.96226 vs 0.96251; same order on 2024-26. Proportional scaling gives the
    longshot too much of the margin (away at 10-15% priced 12.6%, landed 9.7%).
    """
    pi = [1 / x for x in prices]
    total = sum(pi)
    if total <= 1.0 + 1e-9:
        return tuple(x / total for x in pi)

    def excess(z):
        return sum((math.sqrt(z * z + 4 * (1 - z) * x * x / total) - z) / (2 * (1 - z)) for x in pi) - 1
    lo, hi = 0.0, 0.4
    if excess(lo) * excess(hi) > 0:
        return tuple(x / total for x in pi)
    for _ in range(60):
        mid = (lo + hi) / 2
        if excess(lo) * excess(mid) <= 0:
            hi = mid
        else:
            lo = mid
    z = (lo + hi) / 2
    p = [(math.sqrt(z * z + 4 * (1 - z) * x * x / total) - z) / (2 * (1 - z)) for x in pi]
    return tuple(v / sum(p) for v in p)
GOAL_SOURCE = "market_implied"  # Score matrix for goal markets when a price exists; see docs.  # Accepted bookmaker overround; exchanges sit near zero.
COMPETITIONS = ("PL", "PD", "SA", "BL1", "FL1", "CL", "EL", "ECL", "DED", "PPL", "ELC", "WC", "EC", "SB", "CI",
                "FAC", "FLC", "CDR", "DFB", "CDF", "TDP", "TDL", "SCI")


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
        # The source the count models were fitted on first, when it has enough games (2026-12-13:
        # BSD league stats arrive sooner but may count differently).
        enough = {p for p in names if min(len(s[p]) for s in by_provider) >= min_n}
        providers = sorted(names, key=lambda p: (not (p == "football-data-co-uk" and p in enough),
                                                 -min(len(s[p]) for s in by_provider), p))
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
        scaled = shin([net_odds(r["bookmaker"], x) for x in prices])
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
        pooled = bool(latest) and set(books) <= CONSENSUS
        if len(latest) >= 2 or pooled:
            choices.append((len(latest), provider, latest, moves, pooled))
    if not choices:
        return None
    count, provider, latest, moves, pooled = max(choices, key=lambda c: (c[0], c[1]))
    current = [median([q[i] for q in latest]) for i in range(3)]
    current = [v / sum(current) for v in current]
    movement = [0.0, 0.0, 0.0]
    if len(moves) >= 2 or pooled and moves:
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
    by_provider, names = defaultdict(list), defaultdict(set)
    for (provider, book), times in books.items():
        latest = times[max(times)]
        if latest is not None:
            by_provider[provider].append(latest)
            names[provider].add(book)
    choices = [(len(v), p, v) for p, v in by_provider.items() if len(v) >= 2 or names[p] <= CONSENSUS]
    if not choices:
        return None
    return median(max(choices)[2])


def best_prices(rows, fixture, now, stamp):
    """Best decimal price per priced outcome over books quoted in the last six hours.

    Keys: (market key, side) for 1X2, double chance (1X2 key, side "no": 1/(1/x + 1/y) from the
    same book), over/under 1.5 2.5 3.5 and both teams to score. Only each book's latest quote
    counts; quotes outside MARGIN are ignored. The consensus feed (an average of books) is used
    only for outcomes no single book quotes, so cup picks get a reference price too
    (owner 2026-12-13: measure the real return of every priced pick).
    """
    latest = {}
    for r in rows:
        at = stamp(r["observed_at"])
        kind = r.get("market", "1X2_FT")
        prices = r["decimal"]
        line = kind.startswith("KEY:")  # Bookmaker lines read once in the morning: valid all day.
        names = [(kind[4:], "yes"), (kind[4:], "no")] if line else VIEW_MARKETS.get(kind)
        if (r["match_id"] != fixture["match_id"] or names is None
                or not now - timedelta(hours=LINE_HOURS if line else 6) <= at <= now or not isinstance(prices, list)
                or len(prices) != len(names)
                or not all(bounded_number(p, 1.01, 1000) for p in prices)
                or not MARGIN[0] <= sum(1 / x for x in prices) - 1 <= MARGIN[1]):
            continue
        key = (r["provider"], r["bookmaker"], kind)
        if key not in latest or latest[key][0] < at:
            latest[key] = (at, prices)
    best, fallback = {}, {}
    for (provider, book, kind), (_, prices) in sorted(latest.items()):
        prices = [net_odds(book, x) for x in prices]
        quotes = list(zip([(kind[4:], "yes"), (kind[4:], "no")] if kind.startswith("KEY:") else VIEW_MARKETS[kind],
                          prices))
        if kind == "1X2_FT":
            h, d, a = prices
            quotes += [(("home", "no"), 1 / (1 / d + 1 / a)), (("draw", "no"), 1 / (1 / h + 1 / a)),
                       (("away", "no"), 1 / (1 / h + 1 / d))]
        target = fallback if book in CONSENSUS else best
        for name, price in quotes:
            if name not in target or price > target[name]["odds"]:  # Ties keep the first book by name.
                target[name] = {"odds": price, "bookmaker": book, "provider": provider}
    return {**fallback, **best}


VIEW_MARKETS = {"1X2_FT": [("home", "yes"), ("draw", "yes"), ("away", "yes")],
                "OU15_FT": [("goals_over_1.5", "yes"), ("goals_over_1.5", "no")],
                "OU25_FT": [("goals_over_2.5", "yes"), ("goals_over_2.5", "no")],
                "OU35_FT": [("goals_over_3.5", "yes"), ("goals_over_3.5", "no")],
                "BTTS_FT": [("btts", "yes"), ("btts", "no")]}
VIEW_GAP = 0.10
LINE_HOURS = 16


def offered(prices):
    """Lines the bookmaker lists per market group ("home_over", "home_sot_over"...), from KEY rows."""
    out = {}
    for (key, _side) in prices:
        group = select.line_group(key)
        if group:
            out.setdefault(group, set()).add(key)
    return out  # Engine and market this far apart: the pick is flagged as a disagreement.


def market_view(rows, fixture, now, stamp):
    """Margin-free probability per outcome from the latest quotes of the last six hours.

    Consensus books count here: this is what the market thinks, not a price to play.
    (key, side) -> {"probability", "bookmaker", "provider"}; the first book by name wins a tie."""
    latest = {}
    for r in rows:
        kind = r.get("market", "1X2_FT")
        prices = r.get("decimal")
        if (r.get("match_id") != fixture["match_id"] or kind not in VIEW_MARKETS or not isinstance(prices, list)
                or len(prices) != len(VIEW_MARKETS[kind]) or not all(bounded_number(p, 1.01, 1000) for p in prices)
                or not MARGIN[0] <= sum(1 / x for x in prices) - 1 <= MARGIN[1]):
            continue
        at = stamp(r["observed_at"])
        if not now - timedelta(hours=6) <= at <= now:
            continue
        key = (kind, r["provider"], r["bookmaker"])
        if key not in latest or latest[key][0] < at:
            latest[key] = (at, prices)
    view = {}
    for (kind, provider, book), (_, prices) in sorted(latest.items()):
        total = sum(1 / x for x in prices)
        for name, price in zip(VIEW_MARKETS[kind], prices):
            view.setdefault(name, {"probability": (1 / price) / total, "bookmaker": book, "provider": provider})
    return view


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
        values = sorted((m for m in r.get("tactical", []) if field in m["metrics"] and stamp(m["observed_at"]) <= now),
                        key=lambda m: m.get("provider") != "football-data-co-uk")  # As fit(): the models' source first.
        if values:
            seen.append(values[0]["metrics"][field])
    if len(seen) < 20:
        prior = markets.COUNT_MODEL[field]["prior"] if field in markets.COUNT_MODEL else select.prior(field)
        return prior, len(seen)
    return (mean(v[0] for v in seen), mean(v[1] for v in seen)), len(seen)


def venue_stat(history, fixture, now, stamp, field):
    """Venue means of one post-match count for both clubs, with the league's per-side means."""
    venue = fit(history, fixture, now, field, stamp)
    if venue is None:
        return None
    values, counts, provider = venue
    league, league_n = league_counts(history, fixture, now, stamp, field)
    return {"values": values, "counts": counts, "league": league, "provider": provider, "league_n": league_n}


def team_cards(history, fixture, now, stamp, team, last=10, minimum=5):
    """(cards received, cards provoked in opponents) per game over the club's last games in this
    competition and season, all venues; None with fewer than `minimum` games carrying cards."""
    played = sorted((r for r in history if r["competition"] == fixture["competition"]
                     and r["season"] == fixture["season"] and team in (r["home"], r["away"])
                     and stamp(r["final_at"]) < now and stamp(r["observed_at"]) <= now
                     and r["match_id"] != fixture["match_id"]), key=lambda r: stamp(r["final_at"]), reverse=True)
    pairs = []
    for r in played:
        values = [m["metrics"]["cards"] for m in r.get("tactical", [])
                  if "cards" in m["metrics"] and stamp(m["observed_at"]) <= now]
        if not values:
            continue
        home, away = values[0]
        pairs.append((home, away) if r["home"] == team else (away, home))
        if len(pairs) == last:
            break
    if len(pairs) < minimum:
        return None
    return mean(p[0] for p in pairs), mean(p[1] for p in pairs)


def season_games(history, fixture, now, stamp, team):
    return sum(1 for r in history if r["competition"] == fixture["competition"] and r["season"] == fixture["season"]
               and team in (r["home"], r["away"]) and stamp(r["final_at"]) < now
               and stamp(r["observed_at"]) <= now and r["match_id"] != fixture["match_id"])


def team_form(history, fixture, now, stamp, stats):
    """{field: (home for, home against, away for, away against)}: both clubs' last games in this competition
    and season, all venues, shrunk and divided by the league's per-side mean. None if a count is missing."""
    out = {}
    for field in select.FORM_FIELDS:
        if stats.get(field) is None:
            return None
        level = sum(stats[field]["league"]) / 2
        row = []
        for club in (fixture["home"], fixture["away"]):
            played = sorted((r for r in history if r["competition"] == fixture["competition"]
                             and r["season"] == fixture["season"] and club in (r["home"], r["away"])
                             and stamp(r["final_at"]) < now and stamp(r["observed_at"]) <= now
                             and r["match_id"] != fixture["match_id"]), key=lambda r: stamp(r["final_at"]), reverse=True)
            pairs = []
            for r in played:
                values = sorted((m for m in r.get("tactical", []) if field in m["metrics"] and stamp(m["observed_at"]) <= now),
                                key=lambda m: m.get("provider") != "football-data-co-uk")  # As league_counts().
                if values:
                    h, a = values[0]["metrics"][field]
                    pairs.append((h, a) if r["home"] == club else (a, h))
                if len(pairs) == select.FORM_GAMES:
                    break
            for side in (0, 1):
                row.append((sum(p[side] for p in pairs) + select.FORM_SHRINK * level)
                           / (len(pairs) + select.FORM_SHRINK) / level)
        out[field] = tuple(row)
    return out


def count_odds(rows, fixture, now, stamp):
    """Latest consensus [over, under] odds of the corner lines, for the page only: {engine key: [over, under]}."""
    out = {}
    for r in sorted(rows, key=lambda r: stamp(r["observed_at"])):
        m = re.fullmatch(r"CORNERS(\d+\.5)_FT", str(r.get("market")))
        if m and r["match_id"] == fixture["match_id"] and now - timedelta(hours=LINE_HOURS) <= stamp(r["observed_at"]) <= now:
            out[f"corners_over_{m.group(1)}"] = r["decimal"]
    return out


def secondary(fixture, history, now, stamp, matrix, source, fair=None, over=None):
    """Goal lines, multigol, team goals, BTTS, corners, cards, shots and shots on target.

    Counts use the v2 regression when the cross-signal is available (ff_daily_select);
    corners and cards fall back to the earlier venue-and-league blend otherwise.
    """
    goals = markets.goal_markets(matrix)
    out = {"goals_source": source, "goals": {k: v for k, v in goals.items() if k not in OUTCOMES},
           "expected_goals": sum((x + y) * matrix[x][y] for x in range(len(matrix)) for y in range(len(matrix)))}
    if source == "market_implied":  # Combos to check on bet365: corrections measured on the price-derived matrix only.
        out["combos"] = markets.combos(matrix)
        out["combo_models"] = markets.combo_models(matrix)
    stats = {}
    for field in ("corners", "cards", "shots", "shots_on_target", "fouls"):
        stats[field] = venue_stat(history, fixture, now, stamp, field)
    form = team_form(history, fixture, now, stamp, stats) if fair and over else None
    for kind, (field, cross_field) in select.FIELDS.items():
        main, cross = stats[field], stats[cross_field]
        if main is None:
            out[kind] = None
            continue
        recent = None
        if kind == "cards" and cross is not None and fair:
            recent = [team_cards(history, fixture, now, stamp, club) for club in (fixture["home"], fixture["away"])]
            recent = None if None in recent else recent
        if recent is not None:
            progress = season_games(history, fixture, now, stamp, fixture["home"]) / 34
            mh, ma = select.expected_cards_v3((main["values"], main["counts"], main["league"]),
                                              (cross["values"], cross["counts"], cross["league"]), fair, recent, progress)
            probs, model = select.probabilities(kind, mh, ma, "cards_v3"), "v3"
        elif cross is not None:
            mh, ma = select.expected_v2(kind, (main["values"], main["counts"], main["league"]),
                                        (cross["values"], cross["counts"], cross["league"]), fair)
            probs, model = select.probabilities(kind, mh, ma), "v2"
        elif kind in markets.COUNT_MODEL:
            mh, ma = markets.expected_counts(main["values"], main["league"], kind)
            probs, model = markets.count_markets(kind, mh, ma), "v1"
        else:
            out[kind] = None
            continue
        if form and model in ("v2", "v3"):
            mh, ma = select.expected_v4(kind, (mh, ma), main["league"], fair, over, form)
            probs, model = select.probabilities_v4(kind, mh, ma), "v4"
        out[kind] = {"provider": main["provider"], "venue_counts": main["counts"], "league_matches": main["league_n"],
                     "expected": [mh, ma], "probabilities": probs, "model": model}
    fouls = stats["fouls"]
    if fouls is not None:
        v = select.shrunk(fouls["values"], fouls["counts"], fouls["league"])
        out["expected_fouls"] = sum(v) / 2
    return out


def selection(fixture, extra, one_x_two, fair, prices, history=(), now=None, stamp=None, view=None):
    """Chosen market, readability, match patterns and price check for one forecast.

    A competition without frozen base rates (Champions League...) gets them from its own
    stored results (select.derived_rates); then only goal and 1X2 markets can be chosen."""
    probs = dict(extra["goals"])
    probs.update({k: one_x_two[k] for k in OUTCOMES})
    for kind in select.FIELDS:
        if extra.get(kind):
            probs.update(extra[kind]["probabilities"])
    derived = None
    if select.frozen_rates(fixture["competition"]) is None and now is not None:
        scores = [tuple(h["score"]) for h in history if h["competition"] == fixture["competition"]
                  and stamp(h["final_at"]) <= now]
        derived = select.derived_rates(scores)
    tables = cup.CALIBRATION if derived is not None and extra.get("goals_source") == "cup_profile" else None
    ranked = select.choose(fixture["competition"], probs, derived, tables, offered=offered(prices), prices=prices,
                           direct={k for k in select.FIELDS if (extra.get(k) or {}).get("model") == "v4"})
    expected = {k: extra[k]["expected"] for k in select.FIELDS if extra.get(k)}
    if "expected_fouls" in extra:
        expected["fouls"] = extra["expected_fouls"]
    tags = select.patterns(fair, extra.get("expected_goals"), expected)
    if ranked is None:
        return {"chosen": None, "patterns": tags}
    price = select.price_check(ranked, prices)
    out = {**{k: v for k, v in ranked.items() if k != "probabilities"}, "patterns": tags, "price": price}
    lines = {}
    for (key, side), q in prices.items():  # Over/under lines the bookmaker lists, for the page.
        if key not in OUTCOMES and key != "btts":
            lines.setdefault(key, {})[side] = round(q["odds"], 2)
    if lines:
        out["book_lines"] = {k: v for k, v in sorted(lines.items()) if "yes" in v and "no" in v}
    seen = (view or {}).get((ranked["chosen"]["key"], ranked["chosen"]["side"]))
    if seen:  # What the market gives the same pick, beside the engine's own figure.
        gap = ranked["chosen"]["probability"] - seen["probability"]
        out["market_view"] = {**seen, "gap": gap, "disagree": abs(gap) >= VIEW_GAP}
    if derived is not None:
        out["base_rates"] = {"source": "competition_results", "results": len(scores)}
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
    implied = markets.score_matrix(*markets.implied_rates(normalized[0], normalized[2], priced, MARKET_RHO), MARKET_RHO)
    extra = secondary(fixture, history, now, stamp, implied, "market_implied", normalized, priced)
    extra["count_odds"] = count_odds(odds, fixture, now, stamp)
    one_x_two = {k: normalized[i] for i, k in enumerate(OUTCOMES)}
    extra["selection"] = selection(fixture, extra, one_x_two, normalized, best_prices(odds, fixture, now, stamp),
                                   history, now, stamp, market_view(odds, fixture, now, stamp))
    profiles = {"market_only": {**{k: normalized[i] for i, k in enumerate(OUTCOMES)},
                                "total_ge_3": over, "both_score": both}}
    diagnostics = {}
    club = cup.profile(history, fixture, now, stamp)
    if club:  # Challenger only: never tested against prices (ff_daily_cup.py).
        profiles["cup_profile"] = {k: club[k] for k in KEYS}
        diagnostics["cup_profile"] = {"leagues": club["leagues"], "league_games": club["league_games"],
                                      "lambda_home": club["lambda_home"], "lambda_away": club["lambda_away"]}
    elo_challenger(profiles, diagnostics, history, fixture, now, stamp)
    return {"profiles": profiles,
            "markets": extra,
            "venue_counts": None, "team_profile": None, "xg": None,
            "market": {"provider": provider, "books": books, "fair_1x2": normalized, "movement": movement},
            "diagnostics": diagnostics, "tactical_context": {}, "news_context": [], "news_changes_probability": False}


def elo_challenger(profiles, diagnostics, history, fixture, now, stamp):
    """Cross-league Elo profile of a cup match, kept beside the forecast and scored, never applied."""
    elo = cup.elo_profile(history, fixture, now, stamp)
    if elo:
        profiles["global_elo"] = {k: elo[k] for k in KEYS}
        diagnostics["global_elo"] = {k: elo[k] for k in ("gap", "expected", "lambda_home", "lambda_away")}


def cup_only(fixture, history, club, now, stamp):
    """A cup match with no price and no venue history: the cup profile is the forecast."""
    extra = secondary(fixture, history, now, stamp, club["matrix"], "cup_profile", None)
    one_x_two = {k: club[k] for k in OUTCOMES}
    extra["selection"] = selection(fixture, extra, one_x_two, None, {}, history, now, stamp)
    out = {"profiles": {"cup_profile": {k: club[k] for k in KEYS}},
           "markets": extra, "venue_counts": None, "team_profile": None, "xg": None, "market": None,
           "diagnostics": {"cup_profile": {"leagues": club["leagues"], "league_games": club["league_games"],
                                           "lambda_home": club["lambda_home"], "lambda_away": club["lambda_away"]}},
           "tactical_context": {}, "news_context": [], "news_changes_probability": False}
    elo_challenger(out["profiles"], out["diagnostics"], history, fixture, now, stamp)
    return out


# Absence index per match (ff_daily_bsd.weigh_absences), set by ff_daily.run from bsd-state.json.
ABSENCES = {}
# Goal-rate effect of a side's missing goal contributions: lambda * exp(-ABSENCE_ATTACK * share).
# A prior, not a fit: there is no absence history to learn it from yet. Challenger only.
ABSENCE_ATTACK = 0.3


def absence_challenger(p, fixture, now, stamp):
    """Diagnostic and challenger profile 'absences' from the match's absence index."""
    index = ABSENCES.get(fixture["match_id"])
    if not p or not index or stamp(index["at"]) > now:
        return p
    p.setdefault("diagnostics", {})["absences"] = {s: index[s] for s in ("home", "away") if s in index}
    goals = (p.get("markets") or {}).get("goals") or {}
    rate = lambda k: -math.log(1 - goals[k]) if 0 < goals.get(k, 0) < 1 else None
    lh, la = rate("home_over_0.5"), rate("away_over_0.5")
    if lh is None or la is None:
        return p
    lh *= math.exp(-ABSENCE_ATTACK * index.get("home", {}).get("attack", 0.0))
    la *= math.exp(-ABSENCE_ATTACK * index.get("away", {}).get("attack", 0.0))
    matrix = markets.score_matrix(lh, la, 0.0)
    out = {"home": 0.0, "draw": 0.0, "away": 0.0, "total_ge_3": 0.0, "both_score": 0.0}
    for x, row in enumerate(matrix):
        for y, q in enumerate(row):
            out["home" if x > y else "draw" if x == y else "away"] += q
            out["total_ge_3"] += q * (x + y >= 3)
            out["both_score"] += q * (x > 0 and y > 0)
    p["profiles"]["absences"] = out
    return p


def forecast(fixture, history, odds, signals, now, stamp):
    return absence_challenger(_forecast(fixture, history, odds, signals, now, stamp), fixture, now, stamp)


def _forecast(fixture, history, odds, signals, now, stamp):
    # A cup is never fitted like a league: three to eight cup games of a club (qualifiers against
    # far weaker or stronger sides) gave 1X2 reads such as Getafe 34% at home to an Andorran
    # club. Cups take the price (market_only) or, without one, the club profile (2026-12-10).
    score_fit = None if fixture["competition"] in cup.CUPS else fit(history, fixture, now, "score", stamp)
    if score_fit is None:
        prices = market(odds, fixture, now, stamp)
        if prices:
            return market_only(fixture, history, prices, odds, now, stamp)
        club = cup.profile(history, fixture, now, stamp)
        return cup_only(fixture, history, club, now, stamp) if club else None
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
        # Agreement of the statistical model with the price (model_agreement compares only base and
        # strength, two fits of the same goals, and read 97% on Hull-Tottenham with the price 20 points away).
        diagnostics["market_agreement"] = 1 - sum(abs(model[k] - normalized[i]) for i, k in enumerate(OUTCOMES)) / 2
    base_matrix = markets.score_matrix(forms["base"]["lambda_home"], forms["base"]["lambda_away"], 0.0)
    if prices and GOAL_SOURCE == "market_implied":
        matrix, source = markets.score_matrix(*markets.implied_rates(normalized[0], normalized[2], total, MARKET_RHO),
                                              MARKET_RHO), "market_implied"
    elif team:
        matrix, source = markets.mix(base_matrix, markets.score_matrix(
            team["lambda_home"], team["lambda_away"], STRENGTH["rho"])), "blend"
    else:
        matrix, source = base_matrix, "base"
    fair = normalized if prices else None
    extra = secondary(fixture, history, now, stamp, matrix, source, fair, diagnostics.get("over25_market"))
    extra["count_odds"] = count_odds(odds, fixture, now, stamp)
    one_x_two = profiles["market"] if prices else model
    extra["selection"] = selection(fixture, extra, one_x_two, fair, best_prices(odds, fixture, now, stamp),
                                   history, now, stamp, market_view(odds, fixture, now, stamp))
    tactical = {}
    for metric in ("shots", "shots_on_target", "corners", "possession_pct", "pressures"):
        sample = fit(history, fixture, now, metric, stamp)
        if sample:
            values, sample_counts, metric_provider = sample
            tactical[metric] = {"provider":metric_provider,"venue_counts":sample_counts,
                                "home_for":values[0],"home_against":values[3],
                                "away_for":values[2],"away_against":values[1]}
    info = [r for r in sorted(signals, key=lambda x:x["observed_at"]) if r["match_id"] == fixture["match_id"]
            and now - timedelta(days=7) <= stamp(r["observed_at"]) <= now][-30:]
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
