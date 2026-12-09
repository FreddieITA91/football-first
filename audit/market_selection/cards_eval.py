"""Cards: does standings pressure, match balance or team-wide card history add to model v2?

Rolling test 2017-18 .. 2026-27 (six leagues). For each test season, models are fitted on the
two seasons before it. v2 = engine model (venue cards, venue fouls, market strength).
v3 = v2 plus:
  - team-wide cards per match over the last 10 games (all venues), own and opponent's;
  - match balance: 1 - |p_home - p_away| from the de-margined price (same for both sides);
  - standings before kickoff: rank of the team and of the opponent (0 top .. 1 bottom),
    points-per-game gap, "direct clash" (ranks within 3), "relegation fight" (either team in
    the bottom four after a third of the season), season progress.
Only matches finished before kickoff are used.

usage: python -I cards_eval.py CODE_DIR DATA_ROOT OUT_JSON
"""
import json
import math
import sys
from collections import defaultdict, deque
from statistics import mean

import big_eval as be

EXTRA = ["team_cards_own", "team_cards_opp", "balance", "rank_own", "rank_opp", "ppg_gap",
         "direct_clash", "relegation_fight", "progress"]


class Table:
    def __init__(self):
        self.pts = defaultdict(lambda: defaultdict(int))
        self.games = defaultdict(lambda: defaultdict(int))
        self.gd = defaultdict(lambda: defaultdict(int))

    def standing(self, key, team):
        teams = sorted(self.games[key], key=lambda t: (-self.pts[key][t], -self.gd[key][t], t))
        n = max(len(teams), 2)
        if team not in self.games[key]:
            return None
        rank = teams.index(team)
        g = self.games[key][team]
        return {"rank": rank / (n - 1), "pos": rank, "teams": len(teams),
                "ppg": self.pts[key][team] / g if g else 0.0, "games": g}

    def add(self, key, g):
        a, b = g["stats"]["goals"]
        for t, gf, ga in ((g["home"], a, b), (g["away"], b, a)):
            self.games[key][t] += 1
            self.gd[key][t] += gf - ga
            self.pts[key][t] += 3 if gf > ga else 1 if gf == ga else 0


def build(games):
    h, table = be.History(), Table()
    recent = defaultdict(lambda: deque(maxlen=10))  # (comp, team) -> (cards own, cards opponent)
    rates = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    items = []
    for g in games:
        key = (g["comp"], g["season"])
        if g["market"] and h.count[g["comp"]] >= 30 and "cards" in g["stats"]:
            rows = be.design(g, h, "cards")
            sh, sa = table.standing(key, g["home"]), table.standing(key, g["away"])
            rh, ra = recent[(g["comp"], g["home"])], recent[(g["comp"], g["away"])]
            if rows and sh and sa and len(rh) >= 5 and len(ra) >= 5 and sh["games"] >= 3 and sa["games"] >= 3:
                lg = h.league_mean(g["comp"], "cards")
                lgm = (lg[0] + lg[1]) / 2
                bal = 1 - abs(g["market"][0] - g["market"][2])
                progress = min(sh["games"] / 34, 1.0)
                clash = float(abs(sh["pos"] - sa["pos"]) <= 3)
                releg = float(progress > 0.33 and (sh["pos"] >= sh["teams"] - 4 or sa["pos"] >= sa["teams"] - 4))
                for i, (me, op, rm, ro) in enumerate(((sh, sa, rh, ra), (sa, sh, ra, rh))):
                    own = mean(x[0] for x in rm)
                    opp = mean(x[1] for x in ro)  # cards the opponent's opponents received = provoked
                    rows[i]["x3"] = rows[i]["x"] + [be.lr(own, lgm), be.lr(opp, lgm), bal, me["rank"], op["rank"],
                                                    me["ppg"] - op["ppg"], clash, releg, progress]
                y = be.truth(g)
                cards_keys = [k for k in y if "cards_" in k]
                items.append({"g": g, "rows": rows, "y": {k: y[k] for k in cards_keys},
                              "b": {k: (rates[g["comp"]][k][0] + 1) / (rates[g["comp"]][k][1] + 2) for k in cards_keys},
                              "tags": {"Equilibrata": bal >= 0.88, "Scontro diretto in classifica": bool(clash),
                                       "Lotta salvezza": bool(releg), "Favorito netto": max(g["market"][0], g["market"][2]) >= 0.6}})
        if "cards" in g["stats"]:
            c = g["stats"]["cards"]
            recent[(g["comp"], g["home"])].append((c[0], c[1]))
            recent[(g["comp"], g["away"])].append((c[1], c[0]))
            for k, v in be.truth(g).items():
                if "cards_" in k:
                    rates[g["comp"]][k][0] += v
                    rates[g["comp"]][k][1] += 1
        table.add(key, g)
        h.add(g)
    return items


def fit(items, field):
    rows = [{"x": r[field], "off": r["off"], "y": r["y"]} for it in items for r in it["rows"]]
    beta = be.fit_poisson(rows)
    size = be.nb_size(rows, [be.predict(beta, r) for r in rows])
    return beta, size


def probs(it, beta, size, field):
    mh, ma = (be.predict(beta, {"x": r[field], "off": r["off"]}) for r in it["rows"])
    return be.count_probs("cards", mh, ma, size), mh + ma


def main():
    root, out = sys.argv[2:4]
    items = build(be.load(root))
    print("items", len(items), flush=True)
    acc = defaultdict(lambda: defaultdict(list))
    seasons, coefs = [], []
    for i in range(2, len(be.SEASONS)):
        train = [it for it in items if it["g"]["season"] in be.SEASONS[i - 2:i]]
        test = [it for it in items if it["g"]["season"] == be.SEASONS[i]]
        if not train or not test:
            continue
        b2, s2 = fit(train, "x")
        b3, s3 = fit(train, "x3")
        coefs.append(b3)
        row = {"season": be.SEASONS[i], "n": len(test)}
        per = defaultdict(list)
        for it in test:
            p2, e2 = probs(it, b2, s2, "x")
            p3, e3 = probs(it, b3, s3, "x3")
            groups = ["Tutte le partite"] + [t for t, on in it["tags"].items() if on]
            for k, y in it["y"].items():
                base, l2, l3 = (it["b"][k] - y) ** 2, (p2[k] - y) ** 2, (p3[k] - y) ** 2
                per["base"].append(base)
                per["v2"].append(l2)
                per["v3"].append(l3)
                for t in groups:
                    acc[t]["base"].append(base)
                    acc[t]["v2"].append(l2)
                    acc[t]["v3"].append(l3)
            total = sum(it["g"]["stats"]["cards"])
            for t in groups:
                acc[t]["err2"].append((e2 - total) ** 2)
                acc[t]["err3"].append((e3 - total) ** 2)
                acc[t]["matches"].append(1)
        row.update({k: mean(v) for k, v in per.items()})
        seasons.append(row)
        print(row, flush=True)

    def ci(diff):
        m = mean(diff)
        sd = math.sqrt(sum((d - m) ** 2 for d in diff) / (len(diff) - 1))
        return m, m - 1.96 * sd / math.sqrt(len(diff)), m + 1.96 * sd / math.sqrt(len(diff))
    groups = []
    for t, a in acc.items():
        g2, lo2, hi2 = ci([b - x for b, x in zip(a["base"], a["v2"])])
        g3, lo3, hi3 = ci([b - x for b, x in zip(a["base"], a["v3"])])
        d, dlo, dhi = ci([x - y for x, y in zip(a["v2"], a["v3"])])
        groups.append({"group": t, "matches": len(a["matches"]), "lines": len(a["base"]),
                       "gain_v2": g2, "gain_v2_lo": lo2, "gain_v2_hi": hi2, "gain_v3": g3, "gain_v3_lo": lo3, "gain_v3_hi": hi3,
                       "v3_minus_v2": d, "v3_minus_v2_lo": dlo, "v3_minus_v2_hi": dhi,
                       "rmse_total_v2": math.sqrt(mean(a["err2"])), "rmse_total_v3": math.sqrt(mean(a["err3"]))})
    names = ["intercetta", "casa", "cartellini propri (campo)", "cartellini provocati avversario (campo)",
             "falli propri (campo)", "falli subiti dall'avversario (campo)", "forza da quote"] + [
        "cartellini propri (ultime 10)", "cartellini provocati avversario (ultime 10)", "partita bilanciata",
        "posizione propria", "posizione avversario", "differenza punti a partita", "scontro diretto", "lotta salvezza",
        "avanzamento stagione"]
    rep = {"items": len(items), "seasons": seasons, "groups": groups,
           "coefficients": [{"feature": n, "mean": mean(c[j] for c in coefs), "min": min(c[j] for c in coefs),
                             "max": max(c[j] for c in coefs)} for j, n in enumerate(names)]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
