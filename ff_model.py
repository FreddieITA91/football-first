"""Frozen independent Poisson model; research only."""
import math

VERSION = "FF-P0"

def probabilities(home_scored, away_conceded, away_scored, home_conceded):
    values = (home_scored, away_conceded, away_scored, home_conceded)
    if any(not math.isfinite(v) or v < 0 for v in values):
        raise ValueError("Invalid input")
    h = .7 * (home_scored + away_conceded) / 2 + .3 * 1.5
    a = .7 * (away_scored + home_conceded) / 2 + .3 * 1.2
    def pmf(l):
        p = [math.exp(-l)]
        for k in range(1, max(50, int(l + 15 * math.sqrt(l) + 10))):
            p.append(p[-1] * l / k)
        return p
    hp, ap = pmf(h), pmf(a)
    win = sum(x*y for i,x in enumerate(hp) for j,y in enumerate(ap) if i>j)
    draw = sum(x*y for x,y in zip(hp,ap))
    total = h+a
    return dict(version=VERSION, lambda_home=h, lambda_away=a,
                home=win, draw=draw, away=1-win-draw,
                total_ge_3=1-math.exp(-total)*(1+total+total**2/2),
                both_score=-math.expm1(-h)*-math.expm1(-a))
