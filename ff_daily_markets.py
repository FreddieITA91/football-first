"""Secondary markets for the private shadow: goal lines, multigol, team goals,
both-teams-to-score, corners and cards. Never modifies frozen FF-P0.

Goal markets are read off one full score matrix, so every line is consistent
with the 1X2 and over 2.5 already forecast. Corners and cards use their own
count model (negative binomial per side) on venue history of the two clubs,
shrunk towards the league's season-to-date averages.

No free source prices these markets, so they carry no bookmaker comparison.
"""
import math

GOAL_LINES = (0.5, 1.5, 2.5, 3.5, 4.5)
MULTIGOL = ((1, 2), (1, 3), (1, 4), (1, 5), (2, 3), (2, 4), (2, 5), (2, 6),
            (3, 4), (3, 5), (3, 6), (4, 6))
TEAM_LINES = (0.5, 1.5, 2.5)
TEAM_MULTIGOL = ((1, 2), (1, 3), (2, 3))
# Wide enough to hold the bookmaker's main line of any match (owner 2026-12-30: with 29.6 shots expected the
# lines stopped at 26.5). The page shows the ones around the expected count.
CORNER_LINES = tuple(n + .5 for n in range(5, 15))
TEAM_CORNER_LINES = tuple(n + .5 for n in range(1, 10))
CARD_LINES = tuple(n + .5 for n in range(1, 8))
TEAM_CARD_LINES = tuple(n + .5 for n in range(0, 5))
SHOT_LINES = tuple(n + .5 for n in range(16, 38))
TEAM_SHOT_LINES = tuple(n + .5 for n in range(4, 25))
SOT_LINES = tuple(n + .5 for n in range(4, 15))
TEAM_SOT_LINES = tuple(n + .5 for n in range(0, 10))
# Market key prefix -> (match lines, team lines). "sot" is shots on target.
COUNT_LINES = {"corners": (CORNER_LINES, TEAM_CORNER_LINES), "cards": (CARD_LINES, TEAM_CARD_LINES),
               "shots": (SHOT_LINES, TEAM_SHOT_LINES), "sot": (SOT_LINES, TEAM_SOT_LINES)}
MAX_GOALS = 10
MAX_COUNT = 40
# Grid-tuned on 2025-26 (six leagues, 1698 matches with venue history), tested
# once on 2026-27 (432): corners Brier 0.227 vs league rate 0.233, cards 0.213
# vs 0.215. Priors are 2025-26 per-side means, used until a league has 20 matches.
COUNT_MODEL = {
    "corners": {"weight": 0.4, "size": 12.0, "prior": (5.37, 4.32)},
    "cards": {"weight": 0.4, "size": 12.0, "prior": (1.83, 2.15)},
}


def poisson(lam, top):
    p = [math.exp(-lam)]
    for k in range(1, top + 1):
        p.append(p[-1] * lam / k)
    return p


def tau(x, y, lh, la, rho):
    if x == 0 and y == 0:
        return 1 - lh * la * rho
    if x == 0 and y == 1:
        return 1 + lh * rho
    if x == 1 and y == 0:
        return 1 + la * rho
    if x == 1 and y == 1:
        return 1 - rho
    return 1.0


def score_matrix(lh, la, rho=0.0):
    """P(home goals = x, away goals = y), Dixon-Coles adjusted, normalised."""
    if not all(math.isfinite(v) and 0 < v <= 60 for v in (lh, la)):
        raise ValueError("Invalid goal rates")
    peak = max(lh, la)
    top = max(MAX_GOALS, int(peak + 10 * math.sqrt(peak) + 10))  # Grows with extreme rates.
    ph, pa = poisson(lh, top), poisson(la, top)
    m = [[max(ph[x] * pa[y] * tau(x, y, lh, la, rho), 0.0) for y in range(top + 1)]
         for x in range(top + 1)]
    total = sum(map(sum, m))
    return [[v / total for v in row] for row in m]


def mix(a, b):
    return [[(x + y) / 2 for x, y in zip(r, s)] for r, s in zip(a, b)]


def label(line):
    return f"{line:.1f}"


def goal_markets(m):
    """Every goal market derived from one score matrix."""
    n = len(m)
    total = [0.0] * (2 * n)
    home, away = [0.0] * n, [0.0] * n
    out = {"home": 0.0, "draw": 0.0, "away": 0.0, "btts": 0.0}
    for x in range(n):
        for y in range(n):
            p = m[x][y]
            total[x + y] += p
            home[x] += p
            away[y] += p
            out["home" if x > y else "away" if y > x else "draw"] += p
            out["btts"] += p * (x > 0 and y > 0)
    for line in GOAL_LINES:
        out[f"goals_over_{label(line)}"] = sum(total[int(line) + 1:])
    for a, b in MULTIGOL:
        out[f"multigol_{a}-{b}"] = sum(total[a:b + 1])
    for side, dist in (("home", home), ("away", away)):
        for line in TEAM_LINES:
            out[f"{side}_over_{label(line)}"] = sum(dist[int(line) + 1:])
        for a, b in TEAM_MULTIGOL:
            out[f"{side}_multigol_{a}-{b}"] = sum(dist[a:b + 1])
    return out


# Combos to check on bet365 (owner 2026-12-21). Ten seasons, 8 leagues (2015-26, 33,491 matches), price-derived
# matrix with MARKET_RHO: these landed above the matrix in both halves (2015-19 / 2020-26) and in 10-11 of 11
# seasons, at 55-85% stated. Shift = smaller half's gap x n/(n+500). Away mirrors and other combos were
# weaker or unstable (X2 + under 4.5: -0.2 / +1.9 points) and are left out. Over/under combos (owner 2026-12-22):
# 1X + over 2.5 and 1X + under 3.5 kept; 1X + over 1.5 (+1.5 / +0.2) and 1X + multigol 2-5 (+2.4 / +0.3) lost
# their edge once the draw was corrected; every 12 and X2 combo was overstated or unstable, 1 + over 1.5 too.
# Each match shows its COMBO_TOP most likely combos; of twins differing only by 0-0 the likelier is kept.
#   key: (label, test on (home goals, away goals), points added)
COMBOS = {
    "combo_1x_mg1-4": ("1X + multigol 1-4", lambda x, y: x >= y and 1 <= x + y <= 4, 0.025),   # +2.6 / +2.6, n 16,189
    "combo_1x_mg1-3": ("1X + multigol 1-3", lambda x, y: x >= y and 1 <= x + y <= 3, 0.035),   # +5.7 / +5.9, n 816
    "home_multigol_1-3": ("Casa multigol 1-3", lambda x, y: 1 <= x <= 3, 0.019),               # +2.7 / +1.9, n 32,127
    "home_multigol_1-2": ("Casa multigol 1-2", lambda x, y: 1 <= x <= 2, 0.022),               # +2.8 / +2.2, n 24,578
    "combo_1x_o2.5": ("1X + over 2.5", lambda x, y: x >= y and x + y >= 3, 0.010),            # +1.2 / +1.2, n 2,526
    "combo_1x_u3.5": ("1X + under 3.5", lambda x, y: x >= y and x + y <= 3, 0.007),           # +1.0 / +0.8, n 11,271
}
COMBO_BAND = (0.55, 0.85)
COMBO_SAFETY = 1.03  # Minimum odds asked: break-even x 1.03.
COMBO_TOP = 3
COMBO_TWINS = (("combo_1x_mg1-3", "combo_1x_u3.5"),)


LIVE_SHIFT = {}  # Weekly live correction per combo (ff_daily_autocal), replacing the ten-season one.


def use_combo_shift(value):
    """Install the live combo corrections (key -> points as a fraction), or remove them (None)."""
    LIVE_SHIFT.clear()
    for k, v in (value or {}).items():
        if k in COMBOS and isinstance(v, (int, float)):
            LIVE_SHIFT[k] = float(v)


def combo_shift(key):
    return LIVE_SHIFT.get(key, COMBOS[key][2])


def combo_models(m):
    """Matrix probability of every combo inside the tested band, shown or not: what the live
    recalibration learns from (owner 2026-12-22)."""
    n = len(m)
    out = {}
    for key, (_, test, _) in COMBOS.items():
        p = sum(m[x][y] for x in range(n) for y in range(n) if test(x, y))
        if COMBO_BAND[0] <= p <= COMBO_BAND[1]:
            out[key] = round(p, 4)
    return out


def combos(m):
    """The COMBO_TOP likeliest combos of one price-derived score matrix inside the tested band:
    model, corrected probability and minimum odds. A combo whose correction fell to zero or below
    (no edge left in the live results) is not shown."""
    out = {}
    for key, p in combo_models(m).items():
        shift = combo_shift(key)
        if shift <= 0:
            continue
        q = min(p + shift, 0.97)
        out[key] = {"label": COMBOS[key][0], "p_model": p, "p": round(q, 4), "min_odds": round(COMBO_SAFETY / q, 2)}
    for a, b in COMBO_TWINS:
        if a in out and b in out:
            del out[a if out[a]["p"] < out[b]["p"] else b]
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["p"])[:COMBO_TOP])


def combo_hit(key, score):
    """0/1 outcome of a combo on a final score (home goals, away goals); None for an unknown key."""
    c = COMBOS.get(key)
    return None if c is None else int(c[1](*score))


def implied_rates(home, away, over=None, rho=-0.05):
    """Goal rates whose score matrix reproduces a priced 1X2 (and over 2.5).

    Deterministic coarse-to-fine search on squared error; no randomness."""
    def loss(lh, la):
        ph, pa = poisson(lh, MAX_GOALS), poisson(la, MAX_GOALS)
        h = a = low = norm = 0.0
        for x, p in enumerate(ph):
            for y, q in enumerate(pa):
                v = p * q * (tau(x, y, lh, la, rho) if x < 2 and y < 2 else 1.0)
                norm += v
                if x > y:
                    h += v
                elif y > x:
                    a += v
                if x + y <= 2:
                    low += v
        e = (h / norm - home) ** 2 + (a / norm - away) ** 2
        return e + ((1 - low / norm - over) ** 2 if over is not None else 0.0)
    best = min(((loss(h / 10, a / 10), h / 10, a / 10) for h in range(2, 41, 2) for a in range(2, 41, 2)))
    _, lh, la = best
    step = 0.1
    while step > 0.0001:
        moved = True
        while moved:
            moved = False
            for dh, da in ((step, 0), (-step, 0), (0, step), (0, -step),
                           (step, step), (-step, -step), (step, -step), (-step, step)):
                h, a = lh + dh, la + da
                if 0.05 <= h <= 6 and 0.05 <= a <= 6:
                    v = loss(h, a)
                    if v < best[0] - 1e-15:
                        best, lh, la, moved = (v, h, a), h, a, True
        step /= 2
    return lh, la


def negative_binomial(mean, size, top=MAX_COUNT):
    """P(N = k) with given mean and size (dispersion); size=inf is Poisson."""
    if not (math.isfinite(mean) and 0 < mean < 100) or not size > 0:
        raise ValueError("Invalid count parameters")
    if math.isinf(size):
        p = poisson(mean, top)
    else:
        q = size / (size + mean)
        p = [q ** size]
        for k in range(1, top + 1):
            p.append(p[-1] * (k - 1 + size) / k * (1 - q))
    rest = max(1 - sum(p), 0.0)
    p[-1] += rest
    return p


def expected_counts(venue, league, kind):
    """Shrunk per-side means: venue = (home_for, away_against, away_for, home_against)."""
    w = COUNT_MODEL[kind]["weight"]
    lh, la = league
    return (w * (venue[0] + venue[1]) / 2 + (1 - w) * lh,
            w * (venue[2] + venue[3]) / 2 + (1 - w) * la)


# Correlation between the two teams' corners and shots around their means (owner review 2026-12-30): one
# side attacks at the other's expense, so the total varies less than two independent counts. Chosen on
# 2015-20 (12,294 matches), checked on 2020-26 (16,645): over 7.5 corners stated 70.3% -> 73.1%, landed 73.6%;
# over 20.5 shots 72.2% -> 74.7%, landed 76.1%; Brier better in both periods and in 2026-27. Cards (+0.19)
# and shots on target (-0.02) did not improve on 2015-20 and stay independent.
TOTAL_RHO = {"corners": -0.20, "shots": -0.20}


def total_distribution(kind, mh, ma, size, ph, pa):
    """P(total = k) of a two-sided count: negative binomial with the correlated variance, else independent."""
    rho = TOTAL_RHO.get(kind)
    if rho:
        vh, va = mh + mh * mh / size, ma + ma * ma / size
        extra = vh + va + 2 * rho * math.sqrt(vh * va) - (mh + ma)
        return negative_binomial(mh + ma, (mh + ma) ** 2 / extra if extra > 1e-6 else math.inf)
    total = [0.0] * (2 * len(ph))
    for x, p in enumerate(ph):
        for y, q in enumerate(pa):
            total[x + y] += p * q
    return total


def count_markets(kind, mh, ma, size=None, total_size=None):
    """total_size: dispersion of the match total when the model measured it (count model v4)."""
    size = COUNT_MODEL[kind]["size"] if size is None else size
    ph, pa = negative_binomial(mh, size), negative_binomial(ma, size)
    total = negative_binomial(mh + ma, total_size) if total_size else total_distribution(kind, mh, ma, size, ph, pa)
    lines, team = COUNT_LINES[kind]
    out = {f"{kind}_over_{label(t)}": sum(total[int(t) + 1:]) for t in lines}
    for side, dist in (("home", ph), ("away", pa)):
        for t in team:
            out[f"{side}_{kind}_over_{label(t)}"] = sum(dist[int(t) + 1:])
    return out


def truth(score, corners=None, cards=None, shots=None, sot=None):
    """Observed 0/1 outcome of every market that the data can settle."""
    s, t = score
    hit = {"btts": int(s > 0 and t > 0)}
    for line in GOAL_LINES:
        hit[f"goals_over_{label(line)}"] = int(s + t > line)
    for a, b in MULTIGOL:
        hit[f"multigol_{a}-{b}"] = int(a <= s + t <= b)
    for side, g in (("home", s), ("away", t)):
        for line in TEAM_LINES:
            hit[f"{side}_over_{label(line)}"] = int(g > line)
        for a, b in TEAM_MULTIGOL:
            hit[f"{side}_multigol_{a}-{b}"] = int(a <= g <= b)
    for kind, pair in (("corners", corners), ("cards", cards), ("shots", shots), ("sot", sot)):
        lines, team = COUNT_LINES[kind]
        if pair is None:
            continue
        h, a = pair
        for t in lines:
            hit[f"{kind}_over_{label(t)}"] = int(h + a > t)
        for side, v in (("home", h), ("away", a)):
            for t in team:
                hit[f"{side}_{kind}_over_{label(t)}"] = int(v > t)
    return hit
