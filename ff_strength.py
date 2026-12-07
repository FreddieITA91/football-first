"""Team-strength challenger for the private shadow cycle (standard library only).

A Poisson attack/defence model with home advantage (Maher, 1982), fitted by
maximum likelihood on same-competition, same-season results available before
the forecast, with exponential time decay and shrinkage of every team towards
the league average. Score probabilities use the Dixon-Coles (1997) low-score
correction. It never modifies the frozen FF-P0 model.
"""
import math

MAX_GOALS = 10


def fit(matches, now_days, *, decay=0.0, prior=4.0, iterations=60):
    """matches: (home, away, home_goals, away_goals, age_days). Returns parameters.

    prior is the weight, in matches, of a pseudo-observation pulling each team
    towards league-average attack and defence.
    """
    teams = sorted({m[0] for m in matches} | {m[1] for m in matches})
    w = [math.exp(-decay * m[4]) for m in matches]
    total = sum(w)
    if not teams or total <= 0:
        return None
    gh = sum(wi * m[2] for wi, m in zip(w, matches)) / total
    ga = sum(wi * m[3] for wi, m in zip(w, matches)) / total
    mu = math.log(max((gh + ga) / 2, 0.05))
    home = math.log(max(gh, 0.05) / max(ga, 0.05)) / 2
    att = {t: 0.0 for t in teams}
    dfn = {t: 0.0 for t in teams}
    base = math.exp(mu)
    for _ in range(iterations):
        # Attack: goals scored / expected goals with attack = 0, plus prior.
        num = {t: prior * base for t in teams}
        den = {t: prior * base for t in teams}
        for wi, (h, a, x, y, _) in zip(w, matches):
            num[h] += wi * x
            den[h] += wi * math.exp(mu + home - dfn[a])
            num[a] += wi * y
            den[a] += wi * math.exp(mu - home - dfn[h])
        att = {t: math.log(num[t] / den[t]) for t in teams}
        # Defence: expected conceded with defence = 0 / goals conceded, plus prior.
        num = {t: prior * base for t in teams}
        den = {t: prior * base for t in teams}
        for wi, (h, a, x, y, _) in zip(w, matches):
            num[a] += wi * math.exp(mu + home + att[h])
            den[a] += wi * x
            num[h] += wi * math.exp(mu - home + att[a])
            den[h] += wi * y
        dfn = {t: math.log(num[t] / den[t]) for t in teams}
        # Re-centre so mu and home carry the league level.
        ca = sum(att.values()) / len(teams)
        cd = sum(dfn.values()) / len(teams)
        att = {t: v - ca for t, v in att.items()}
        dfn = {t: v - cd for t, v in dfn.items()}
        sh = sum(wi * math.exp(home + att[h] - dfn[a]) for wi, (h, a, *_r) in zip(w, matches))
        sa = sum(wi * math.exp(-home + att[a] - dfn[h]) for wi, (h, a, *_r) in zip(w, matches))
        sx = sum(wi * m[2] for wi, m in zip(w, matches))
        sy = sum(wi * m[3] for wi, m in zip(w, matches))
        mu = math.log(max((sx + sy) / (sh + sa), 1e-6))
        if sx > 0 and sy > 0:
            home = math.log((sx / sh) / (sy / sa)) / 2 + home
    return {"mu": mu, "home": home, "att": att, "def": dfn}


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


def probabilities(params, home_team, away_team, rho=-0.05):
    if params is None or home_team not in params["att"] or away_team not in params["att"]:
        return None
    lh = math.exp(params["mu"] + params["home"] + params["att"][home_team] - params["def"][away_team])
    la = math.exp(params["mu"] - params["home"] + params["att"][away_team] - params["def"][home_team])

    def pmf(lam):
        p = [math.exp(-lam)]
        for k in range(1, MAX_GOALS + 1):
            p.append(p[-1] * lam / k)
        return p
    ph, pa = pmf(lh), pmf(la)
    out = {"home": 0.0, "draw": 0.0, "away": 0.0, "total_ge_3": 0.0, "both_score": 0.0}
    total = 0.0
    for x in range(MAX_GOALS + 1):
        for y in range(MAX_GOALS + 1):
            p = max(ph[x] * pa[y] * tau(x, y, lh, la, rho), 0.0)
            total += p
            out["home" if x > y else "away" if y > x else "draw"] += p
            out["total_ge_3"] += p * (x + y >= 3)
            out["both_score"] += p * (x > 0 and y > 0)
    out = {k: v / total for k, v in out.items()}
    out.update(lambda_home=lh, lambda_away=la)
    return out
