"""Eleven-season review of estimates, returns and the bet of the day (docs/daily_shadow.md, 2026-12-29).

usage: PYTHONPATH=. python3 audit/strategies_2026_12_29/strategies.py CSV_DIR
CSV_DIR holds football-data.co.uk files named SEASON_LEAGUE.csv (1516_E0.csv ... 2627_P1.csv). Read only.
"""
import collections
import csv
import datetime as dt
import glob
import itertools
import math
from multiprocessing import Pool
import os
import sys

import ff_daily_model as model

WIN, DC = ("1", "2"), ("1X", "X2", "12")


def num(row, key):
    try:
        v = float(row[key])
    except (KeyError, TypeError, ValueError):
        return None
    return v if 1.005 < v < 1000 else None


def first(row, *names):
    for cols in names:
        v = [num(row, c) for c in cols]
        if all(v):
            return v
    return None


def sides(o, u, po, pu, h, a):
    """(market, odds, fair probability, landed) of 1X2, double chance (from the 1X2 price) and over/under 2.5."""
    out = []
    if o and po:
        w = (h > a, h == a, h < a)
        out += [(k, o[i], po[i], w[i]) for i, k in enumerate("1X2")]
        out += [(k, 1 / (1 / o[i] + 1 / o[j]), po[i] + po[j], w[i] or w[j]) for k, i, j in (("1X", 0, 1), ("X2", 1, 2), ("12", 0, 2))]
    if u and pu:
        out += [("O2.5", u[0], pu[0], h + a > 2), ("U2.5", u[1], pu[1], h + a < 3)]
    return out


def read(path):
    out, season = [], os.path.basename(path)[:4]
    trio = lambda *pre: [[p + x for x in "HDA"] for p in pre]
    pair = lambda *pre: [[p + ">2.5", p + "<2.5"] for p in pre]
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        for r in csv.DictReader(f):
            try:
                h, a = int(r["FTHG"]), int(r["FTAG"])
                day = dt.datetime.strptime(r["Date"], "%d/%m/%Y" if len(r["Date"]) == 10 else "%d/%m/%y").date().isoformat()
            except (KeyError, TypeError, ValueError):
                continue
            avg, uavg = first(r, *trio("Avg", "BbAv")), first(r, *pair("Avg", "BbAv"))
            po, pu = avg and model.shin(avg), uavg and model.shin(uavg)
            out.append({"half": "2015-20" if season < "2000" else "2020-27", "date": day,
                        "b365": sides(first(r, *trio("B365")), first(r, *pair("B365")), po, pu, h, a),
                        "max": sides(first(r, *trio("Max", "BbMx")), first(r, *pair("Max", "BbMx")), po, pu, h, a)})
    return out


def line(name, bets):
    if not bets:
        return
    n, x = len(bets), [w * o - 1 for o, _, w in bets]
    m = sum(x) / n
    ci = 1.96 * math.sqrt(sum((v - m) ** 2 for v in x) / n / n)
    print(f"{name:52} n={n:6} odds {sum(b[0] for b in bets) / n:.2f} stated {sum(b[1] for b in bets) / n:.1%} "
          f"landed {sum(b[2] for b in bets) / n:.1%} return {m:+.1%} +-{ci:.1%}")


def former(matches):
    """Most likely single, double or triple at 55%+ and odds 1.40+, one leg per match (best 14 by value)."""
    legs = [max(z) for z in ([(p, o, w) for _, o, p, w in m if p >= .68 and o >= 1.10] for m in matches) if z]
    legs = sorted(legs, key=lambda x: -x[0] * x[1])[:14]
    best = None
    for n in (1, 2, 3):
        for c in itertools.combinations(legs, n):
            p, o = math.prod(x[0] for x in c), math.prod(x[1] for x in c)
            if p >= .55 and o >= 1.40 and (best is None or (p, p * o) > best[:2]):
                best = (p, p * o, o, all(x[2] for x in c))
    return best and (best[2], best[0], best[3])


def current(matches):
    """Single: straight win 60%+ at 1.40+, else straight win 68%+ at 1.10+, else another read 68%+ at 1.30+."""
    every = [s for m in matches for s in m]
    for ok in (lambda k, o, p: k in WIN and p >= .60 and o >= 1.40, lambda k, o, p: k in WIN and p >= .68 and o >= 1.10,
               lambda k, o, p: k not in WIN and p >= .68 and o >= 1.30):
        z = [(p, p * o, o, w) for k, o, p, w in every if ok(k, o, p)]
        if z:
            p, _, o, w = max(z)
            return o, p, w
    return None


def main(folder):
    with Pool() as pool:
        rows = [m for part in pool.map(read, sorted(glob.glob(os.path.join(folder, "*.csv")))) for m in part]
    print(len(rows), "matches")
    groups = {"straight win": WIN, "double chance": DC, "over/under 2.5": ("O2.5", "U2.5")}
    for name, keys in groups.items():
        for lo, hi in ((.60, .68), (.68, 1), (.84, 1)):
            for half in ("2015-20", "2020-27"):
                line(f"bet365 {name} {lo:.0%}-{hi:.0%} {half}",
                     [(o, p, w) for m in rows if m["half"] == half for k, o, p, w in m["b365"] if k in keys and lo <= p < hi])
    for half in ("2015-20", "2020-27"):
        line(f"best price above fair, straight win 50%+ {half}",
             [(o, p, w) for m in rows if m["half"] == half for k, o, p, w in m["max"] if k in WIN and p >= .5 and p * o > 1])
    days = collections.defaultdict(list)
    for m in rows:
        days[m["half"], m["date"]].append(m["b365"])
    for name, rule in (("former", former), ("current", current)):
        for half in ("2015-20", "2020-27"):
            line(f"bet of the day, {name} rule {half}", [b for (h, _), ms in sorted(days.items()) if h == half for b in [rule(ms)] if b])


if __name__ == "__main__":
    main(sys.argv[1])
