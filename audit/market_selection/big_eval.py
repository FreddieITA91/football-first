"""Large rolling re-test (2015-16 .. 2026-27, six leagues) and an odds-value test.

Part A - market selection and patterns, rolling origin: every test season uses models,
calibration, reliability and pattern thresholds learned on the two seasons before it.
Count models: v1 (same-stat venue history) and v2 (Poisson regression with shots on target,
fouls and market strength). Only data from matches finished before kickoff.

Part B - risk and reward: is the price of the forecast worth taking?
  - favourite by odds band at the average price (does a 1.10 pay for its risk?);
  - "value" bets: forecast probability above the price's implied probability, at the
    average price and at the best price across books; probabilities from the market
    consensus, from the independent team-strength model, and from the engine mix.
Returns per 1 unit staked, with a 95% interval. Pre-match prices as published in the files.

usage: python -I big_eval.py CODE_DIR DATA_ROOT OUT_JSON
DATA_ROOT holds one folder per season code (1516 ... 2627), each with the six CSVs.
"""
import csv
import json
import math
import sys
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median
from zoneinfo import ZoneInfo

CODE = sys.argv[1]
sys.path.insert(0, CODE)
import ff_daily_markets as mk  # noqa: E402
import ff_strength  # noqa: E402

SEASONS = ["1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526", "2627"]
DIVS = {"I1": "SA", "E0": "PL", "D1": "BL1", "N1": "DED", "SP1": "PD", "F1": "FL1"}
LONDON = ZoneInfo("Europe/London")
BOOKS = ("B365", "BW", "IW", "LB", "PS", "WH", "VC", "BFD", "BV", "PP", "SKB", "BFE", "BMGM", "CL", "1XB")
WINDOW, MIN_N, SHRINK = 8, 3, 3.0
V1 = {"corners": 12.0, "cards": 12.0, "shots": 10.0, "sot": 10.0}
LINES = {"shots": ((20.5, 22.5, 24.5, 26.5), (9.5, 11.5, 13.5)),
         "sot": ((6.5, 7.5, 8.5, 9.5), (2.5, 3.5, 4.5)),
         "corners": (mk.CORNER_LINES, mk.TEAM_CORNER_LINES),
         "cards": (mk.CARD_LINES, mk.TEAM_CARD_LINES)}
CROSS = {"corners": ("corners", "shots"), "cards": ("cards", "fouls"),
         "shots": ("shots", "sot"), "sot": ("sot", "shots")}
FAMILY = {"corners": "Angoli", "cards": "Cartellini", "shots": "Tiri", "sot": "Tiri in porta"}
STRENGTH = {"decay": 0.01, "prior": 4.0, "rho": -0.05}


def family(k):
    if k in ("home", "draw", "away"):
        return "1X2"
    if k == "btts":
        return "BTTS"
    if k.startswith("goals_"):
        return "Over/Under gol"
    if k.startswith("multigol"):
        return "Multigol"
    for kind in ("sot", "corners", "cards", "shots"):
        if f"{kind}_" in k:
            return FAMILY[kind]
    return "Gol squadra"


def num(r, k):
    try:
        v = float(r[k])
        return v if math.isfinite(v) else None
    except (KeyError, ValueError, TypeError):
        return None


def demargin(p):
    inv = [1 / x for x in p]
    return [x / sum(inv) for x in inv]


def first(r, names, sides):
    for n in names:
        v = [num(r, n + s) for s in sides]
        if all(x and x > 1.0 for x in v):
            return v
    return None


def kickoff(r):
    t = r.get("Time") or "15:00"
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%y %H:%M"):
        try:
            return datetime.strptime(r["Date"] + " " + t, fmt).replace(tzinfo=LONDON).astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def load(root):
    games = []
    for season in SEASONS:
        for div, comp in DIVS.items():
            path = Path(root) / season / f"{div}.csv"
            if not path.exists():
                continue
            with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
                for r in csv.DictReader(f):
                    if not r.get("FTHG") or not r.get("HomeTeam"):
                        continue
                    ko = kickoff(r)
                    if ko is None:
                        continue
                    books = []
                    for b in BOOKS:
                        p = [num(r, b + s) for s in "HDA"]
                        if all(x and 1.01 <= x <= 1000 for x in p) and -0.02 <= sum(1 / x for x in p) - 1 <= 0.25:
                            books.append(demargin(p))
                    market = None
                    if len(books) >= 2:
                        market = [median(q[i] for q in books) for i in range(3)]
                        market = [v / sum(market) for v in market]
                    ou = []
                    for b in ("B365", "P", "BFE", "Avg", "BbAv"):
                        o, u = num(r, b + ">2.5"), num(r, b + "<2.5")
                        if o and u and o > 1.01 and u > 1.01:
                            ou.append(demargin([o, u])[0])
                    st = {"goals": (int(float(r["FTHG"])), int(float(r["FTAG"])))}
                    for name, (h, a) in (("corners", ("HC", "AC")), ("shots", ("HS", "AS")), ("sot", ("HST", "AST")),
                                         ("fouls", ("HF", "AF"))):
                        v = (num(r, h), num(r, a))
                        if None not in v:
                            st[name] = v
                    y, rd = (num(r, "HY"), num(r, "AY")), (num(r, "HR"), num(r, "AR"))
                    if None not in y + rd:
                        st["cards"] = (y[0] + rd[0], y[1] + rd[1])
                    games.append({"comp": comp, "season": season, "home": r["HomeTeam"], "away": r["AwayTeam"],
                                  "kickoff": ko, "market": market, "over": median(ou) if len(ou) >= 2 else None,
                                  "stats": st,
                                  "avg1x2": first(r, ("Avg", "BbAv"), "HDA"), "max1x2": first(r, ("Max", "BbMx"), "HDA"),
                                  "avgou": first(r, ("Avg", "BbAv"), (">2.5", "<2.5")),
                                  "maxou": first(r, ("Max", "BbMx"), (">2.5", "<2.5"))})
    games.sort(key=lambda g: (g["kickoff"], g["comp"], g["home"]))
    return games


class History:
    def __init__(self):
        self.venue = defaultdict(lambda: deque(maxlen=WINDOW))
        self.league = defaultdict(lambda: defaultdict(lambda: deque(maxlen=400)))
        self.count = defaultdict(int)
        self.results = defaultdict(lambda: deque(maxlen=900))

    def league_mean(self, comp, stat):
        v = self.league[comp][stat]
        if len(v) < 20:
            return None
        return (mean(x[0] for x in v), mean(x[1] for x in v))

    def side(self, g, stat):
        lg = self.league_mean(g["comp"], stat)
        if lg is None:
            return None
        hv = [s[stat] for s in self.venue[(g["comp"], g["home"], "H")] if stat in s]
        av = [s[stat] for s in self.venue[(g["comp"], g["away"], "A")] if stat in s]
        if len(hv) < MIN_N or len(av) < MIN_N:
            return None

        def shr(vals, prior):
            return (sum(vals) + SHRINK * prior) / (len(vals) + SHRINK)
        return {"lg": lg,
                "home_for": shr([x[0] for x in hv], lg[0]), "away_against": shr([x[0] for x in av], lg[0]),
                "away_for": shr([x[1] for x in av], lg[1]), "home_against": shr([x[1] for x in hv], lg[1])}

    def add(self, g):
        st = g["stats"]
        self.venue[(g["comp"], g["home"], "H")].append(st)
        self.venue[(g["comp"], g["away"], "A")].append(st)
        for k, v in st.items():
            self.league[g["comp"]][k].append(v)
        self.count[g["comp"]] += 1
        self.results[g["comp"]].append((g["home"], g["away"], st["goals"][0], st["goals"][1], g["kickoff"]))


def lr(a, b):
    return math.log(max(a, 1e-3) / max(b, 1e-3))


def design(g, h, kind):
    main, cross = CROSS[kind]
    a, c = h.side(g, main), h.side(g, cross)
    if a is None or c is None:
        return None
    mkt = lr(g["market"][0], g["market"][2]) if g["market"] else 0.0
    out = []
    for i, (me, op) in enumerate((("home", "away"), ("away", "home"))):
        lg = a["lg"][i]
        x = [1.0, float(i == 0), lr(a[f"{me}_for"], lg), lr(a[f"{op}_against"], lg),
             lr(c[f"{me}_for"], c["lg"][i]), lr(c[f"{op}_against"], c["lg"][i]), mkt if i == 0 else -mkt]
        v1 = 0.4 * (a[f"{me}_for"] + a[f"{op}_against"]) / 2 + 0.6 * lg
        y = g["stats"][kind][i] if kind in g["stats"] else None
        out.append({"x": x, "off": math.log(lg), "y": y, "v1": v1})
    return out


def solve(A, b):
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        for r in range(n):
            if r != c and M[c][c]:
                f = M[r][c] / M[c][c]
                M[r] = [M[r][j] - f * M[c][j] for j in range(n + 1)]
    return [M[i][n] / M[i][i] if M[i][i] else 0.0 for i in range(n)]


def fit_poisson(rows, ridge=2.0):
    d = len(rows[0]["x"])
    beta = [0.0] * d
    for _ in range(30):
        g = [0.0] * d
        H = [[0.0] * d for _ in range(d)]
        for r in rows:
            mu = math.exp(min(r["off"] + sum(b * x for b, x in zip(beta, r["x"])), 6))
            e = r["y"] - mu
            xs = r["x"]
            for i in range(d):
                g[i] += e * xs[i]
                mx = mu * xs[i]
                Hi = H[i]
                for j in range(i, d):
                    Hi[j] += mx * xs[j]
        for i in range(d):
            for j in range(i):
                H[i][j] = H[j][i]
            if i:
                g[i] -= ridge * beta[i]
                H[i][i] += ridge
        step = solve(H, g)
        beta = [b + s for b, s in zip(beta, step)]
        if max(abs(s) for s in step) < 1e-7:
            break
    return beta


def predict(beta, r):
    return math.exp(r["off"] + sum(b * x for b, x in zip(beta, r["x"])))


def nb_size(rows, means):
    num_, den = 0.0, 0.0
    for r, m in zip(rows, means):
        num_ += m * m
        den += (r["y"] - m) ** 2 - m
    return min(max(num_ / den, 3.0), 200.0) if den > 0 else 200.0


def nb_head(mean_, size, top):
    q = size / (size + mean_)
    p = [q ** size]
    for k in range(1, top + 1):
        p.append(p[-1] * (k - 1 + size) / k * (1 - q))
    return p


def count_probs(kind, mh, ma, size):
    """Only the probabilities needed up to the highest line: fast tails."""
    tot, team = LINES[kind]
    top = int(max(tot)) + 1
    ph, pa = nb_head(max(mh, .05), size, top), nb_head(max(ma, .05), size, top)
    cdf_tot, acc = [], 0.0
    for s in range(top + 1):
        acc += sum(ph[x] * pa[s - x] for x in range(s + 1))
        cdf_tot.append(acc)
    out = {f"{kind}_over_{mk.label(t)}": 1 - cdf_tot[int(t)] for t in tot}
    for side, dist in (("home", ph), ("away", pa)):
        cum = 0.0
        cdf = []
        for v in dist:
            cum += v
            cdf.append(cum)
        for t in team:
            out[f"{side}_{kind}_over_{mk.label(t)}"] = 1 - cdf[int(t)]
    return out


def truth(g):
    st = g["stats"]
    a, b = st["goals"]
    y = mk.truth((a, b))
    y.update(home=int(a > b), draw=int(a == b), away=int(b > a))
    for kind, (tot, team) in LINES.items():
        if kind not in st:
            continue
        hv, av = st[kind]
        for t in tot:
            y[f"{kind}_over_{mk.label(t)}"] = int(hv + av > t)
        for side, v in (("home", hv), ("away", av)):
            for t in team:
                y[f"{side}_{kind}_over_{mk.label(t)}"] = int(v > t)
    return y


def strength_probs(g, h, cache):
    """Independent team-strength model (no prices), refit once per league and day."""
    key = (g["comp"], g["kickoff"].date())
    if key not in cache:
        rows = [r for r in h.results[g["comp"]] if (g["kickoff"] - r[4]).days <= 400]
        params = None
        if len(rows) >= 60:
            sample = [(r[0], r[1], r[2], r[3], (g["kickoff"] - r[4]).total_seconds() / 86400) for r in rows]
            params = ff_strength.fit(sample, 0, decay=STRENGTH["decay"], prior=STRENGTH["prior"])
        cache[key] = params
    return ff_strength.probabilities(cache[key], g["home"], g["away"], STRENGTH["rho"]) if cache[key] else None


def build(games):
    h = History()
    rates = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    items, cache = [], {}
    for g in games:
        if g["market"] and h.count[g["comp"]] >= 30:
            hp, dp, ap = g["market"]
            lam = mk.implied_rates(hp, ap, g["over"])
            P = mk.goal_markets(mk.score_matrix(*lam, -0.05))
            P.update(home=hp, draw=dp, away=ap)
            y = truth(g)
            it = {"g": g, "P": P, "y": y, "lam": lam, "counts": {}, "fouls": h.side(g, "fouls"),
                  "b": {k: (rates[g["comp"]][k][0] + 1) / (rates[g["comp"]][k][1] + 2) for k in y},
                  "strength": strength_probs(g, h, cache)}
            for kind in V1:
                rows = design(g, h, kind)
                if rows:
                    it["counts"][kind] = rows
            items.append(it)
        for k, v in truth(g).items():
            rates[g["comp"]][k][0] += v
            rates[g["comp"]][k][1] += 1
        h.add(g)
    return items


class CountModels:
    def __init__(self, items):
        self.beta, self.size = {}, {}
        for kind in V1:
            rows = [r for it in items for r in it["counts"].get(kind, []) if r["y"] is not None]
            if len(rows) < 400:
                continue
            b = fit_poisson(rows)
            self.beta[kind] = b
            self.size[kind] = nb_size(rows, [predict(b, r) for r in rows])

    def markets(self, it, version):
        P, exp = {}, {}
        for kind, rows in it["counts"].items():
            if version == 1:
                mh, ma, size = rows[0]["v1"], rows[1]["v1"], V1[kind]
            elif kind in self.beta:
                mh, ma, size = predict(self.beta[kind], rows[0]), predict(self.beta[kind], rows[1]), self.size[kind]
            else:
                continue
            P.update(count_probs(kind, mh, ma, size))
            exp[kind] = (mh, ma)
        return P, exp


def calibrator(cases):
    acc = defaultdict(lambda: [[0, 0.0, 0] for _ in range(10)])
    for P, y in cases:
        for k, p in P.items():
            if k in y:
                b = acc[k][min(int(p * 10), 9)]
                b[0] += 1
                b[1] += p
                b[2] += y[k]
    table = {k: [((hit + 10 * (sp / n)) / (n + 10)) if n else None for n, sp, hit in bins] for k, bins in acc.items()}

    def cal(k, p):
        row = table.get(k)
        v = row[min(int(p * 10), 9)] if row else None
        return p if v is None else min(max(v, 0.01), 0.99)
    return cal


def candidates(it, P, cal):
    out = []
    for k, p in P.items():
        if k not in it["y"]:
            continue
        pc, b, y = cal(k, p), it["b"][k], it["y"][k]
        out.append({"key": k, "family": family(k), "pc": pc, "b": b, "y": y, "s": (pc - b) ** 2,
                    "gain": (b - y) ** 2 - (pc - y) ** 2, "conf": max(pc, 1 - pc), "hit": int((pc >= .5) == bool(y))})
    return out


def summarise(xs):
    if not xs:
        return None
    n = len(xs)
    g = [c["gain"] for c in xs]
    m = mean(g)
    sd = math.sqrt(sum((v - m) ** 2 for v in g) / max(n - 1, 1))
    return {"n": n, "gain": m, "gain_lo": m - 1.96 * sd / math.sqrt(n), "gain_hi": m + 1.96 * sd / math.sqrt(n),
            "expected_gain": mean(c["s"] for c in xs), "hit": mean(c["hit"] for c in xs), "conf": mean(c["conf"] for c in xs)}


def features(it, exp):
    f = {"p_home": it["P"]["home"], "p_away": it["P"]["away"], "exp_goals": sum(it["lam"])}
    for kind, (mh, ma) in exp.items():
        f[f"exp_{kind}"] = mh + ma
        f[f"share_{kind}"] = mh / (mh + ma)
    if it["fouls"]:
        fo = it["fouls"]
        f["exp_fouls"] = (fo["home_for"] + fo["away_against"] + fo["away_for"] + fo["home_against"]) / 2
    return f


def quantile(vals, q):
    v = sorted(vals)
    return v[min(int(q * len(v)), len(v) - 1)] if v else None


def pattern_rules(train_feats):
    th = {}
    for k in ("exp_cards", "exp_fouls", "exp_corners", "exp_goals"):
        v = [f[k] for f in train_feats if k in f]
        th[k] = (quantile(v, 0.2), quantile(v, 0.8)) if v else (None, None)
    sh = [abs(f["share_shots"] - 0.5) for f in train_feats if "share_shots" in f]
    th["shot_dom"] = quantile(sh, 0.8)
    return th


def tags(f, th):
    t = []
    if abs(f["p_home"] - f["p_away"]) < 0.12:
        t.append("Equilibrata (1 e 2 entro 12 punti)")
    if max(f["p_home"], f["p_away"]) >= 0.60:
        t.append("Favorito netto (≥ 60%)")
    if f["exp_goals"] >= th["exp_goals"][1]:
        t.append("Da gol (gol attesi nel quinto più alto)")
    if f["exp_goals"] <= th["exp_goals"][0]:
        t.append("Bloccata (gol attesi nel quinto più basso)")
    if "exp_cards" in f and th["exp_cards"][0] is not None:
        if f["exp_cards"] >= th["exp_cards"][1]:
            t.append("Nervosa (cartellini attesi nel quinto più alto)")
        if f["exp_cards"] <= th["exp_cards"][0]:
            t.append("Tranquilla (cartellini attesi nel quinto più basso)")
    if f.get("exp_fouls") is not None and th["exp_fouls"][1] is not None and f["exp_fouls"] >= th["exp_fouls"][1]:
        t.append("Fallosa (falli attesi nel quinto più alto)")
    if "share_shots" in f and th["shot_dom"] is not None and abs(f["share_shots"] - 0.5) >= th["shot_dom"]:
        t.append("Dominio nei tiri (una squadra ne produce molti di più)")
    if "exp_corners" in f and th["exp_corners"][1] is not None and f["exp_corners"] >= th["exp_corners"][1]:
        t.append("Tanti angoli attesi (quinto più alto)")
    return t


def season_run(train, test, version):
    half = len(train) // 2
    m_half, m_full = CountModels(train[:half]), CountModels(train)
    # Reliability per family: calibrate on the first train season half, measure on the second.
    cal_a = calibrator([({**it["P"], **m_half.markets(it, version)[0]}, it["y"]) for it in train[:half]])
    prom, earn = defaultdict(float), defaultdict(float)
    for it in train[half:]:
        groups = defaultdict(list)
        for x in candidates(it, {**it["P"], **m_half.markets(it, version)[0]}, cal_a):
            groups[x["family"]].append(x)
        for f, xs in groups.items():
            top = max(xs, key=lambda x: x["s"])
            prom[f] += top["s"]
            earn[f] += top["gain"]
    rel = {f: max(earn[f] / prom[f], 0.0) for f in prom}
    full_P = [(it, m_full.markets(it, version)) for it in train]
    cal = calibrator([({**it["P"], **P}, it["y"]) for it, (P, _) in full_P])
    # Strength threshold a priori: 80th percentile of the train picks' scores (in-sample).
    train_scores = []
    for it, (P, _) in full_P:
        c = candidates(it, {**it["P"], **P}, cal)
        train_scores.append(max(x["s"] * rel.get(x["family"], 0.0) for x in c))
    strong = quantile(train_scores, 0.8)
    th = pattern_rules([features(it, exp) for it, (_, exp) in full_P])
    rows = []
    for it in test:
        P, exp = m_full.markets(it, version)
        c = candidates(it, {**it["P"], **P}, cal)
        for x in c:
            x["score"] = x["s"] * rel.get(x["family"], 0.0)
        rows.append((it, c, exp))
    return rel, rows, strong, th, m_full


def brier_counts(test, m_full):
    acc = defaultdict(lambda: [[], [], []])
    for it in test:
        p1, p2 = m_full.markets(it, 1)[0], m_full.markets(it, 2)[0]
        for k, p in p2.items():
            if k in it["y"] and k in p1:
                f, y = family(k), it["y"][k]
                acc[f][0].append((it["b"][k] - y) ** 2)
                acc[f][1].append((p1[k] - y) ** 2)
                acc[f][2].append((p - y) ** 2)
    return acc


def part_a(items):
    out = {"seasons": [], "pooled": {}}
    pooled = {1: defaultdict(list), 2: defaultdict(list)}
    strong_fam, types, counts = defaultdict(list), defaultdict(lambda: defaultdict(list)), defaultdict(lambda: [[], [], []])
    rel_all = defaultdict(list)
    for i in range(2, len(SEASONS)):
        train = [it for it in items if it["g"]["season"] in SEASONS[i - 2:i]]
        test = [it for it in items if it["g"]["season"] == SEASONS[i]]
        if not test or not train:
            continue
        row = {"season": SEASONS[i], "n": len(test)}
        for version in (1, 2):
            rel, rows, strong, th, m_full = season_run(train, test, version)
            picked = [max(c, key=lambda x: x["score"]) for _, c, _ in rows]
            one = [max((x for x in c if x["family"] == "1X2"), key=lambda x: x["pc"]) for _, c, _ in rows]
            pooled[version]["picked"] += picked
            pooled[version]["one"] += one
            pooled[version]["strong"] += [x for x in picked if x["score"] >= strong]
            pooled[version]["weak"] += [x for x in picked if x["score"] < strong]
            row[f"v{version}"] = summarise(picked)["gain"]
            if version == 2:
                row["one_x_two"] = summarise(one)["gain"]
                row["strong_share"] = mean(x["score"] >= strong for x in picked)
                row["strong_hit"] = mean(x["hit"] for x in picked if x["score"] >= strong) if any(x["score"] >= strong for x in picked) else None
                for f, r in rel.items():
                    rel_all[f].append(r)
                for x in picked:
                    if x["score"] >= strong:
                        strong_fam[x["family"]].append(x)
                for it, c, exp in rows:
                    groups = defaultdict(list)
                    for x in c:
                        groups[x["family"]].append(x)
                    for t in ["Tutte le partite"] + tags(features(it, exp), th):
                        for f, xs in groups.items():
                            types[t][f].append(max(xs, key=lambda x: x["s"]))
                        types[t]["Scelta del motore"].append(max(c, key=lambda x: x["score"]))
                for f, (a, b, c3) in brier_counts(test, m_full).items():
                    counts[f][0] += a
                    counts[f][1] += b
                    counts[f][2] += c3
        out["seasons"].append(row)
        print(row, flush=True)
    names = {"picked": "Scelta per affidabilità storica", "one": "Sempre 1X2 (esito più probabile)",
             "strong": "Solo segnale forte (soglia fissata prima)", "weak": "Segnale debole (resto delle partite)"}
    out["policies"] = [{"version": f"v{v}", "policy": names[k], **summarise(pooled[v][k])}
                       for v in (1, 2) for k in ("picked", "one", "strong", "weak")]
    out["strong_by_family"] = [{"family": f, **summarise(v)} for f, v in sorted(strong_fam.items(), key=lambda kv: -len(kv[1]))]
    out["types"] = [{"type": t, "family": f, **summarise(xs)} for t, fams in types.items() for f, xs in fams.items()]
    out["count_models"] = [{"family": f, "n": len(a), "base": mean(a), "v1": mean(b), "v2": mean(c)}
                           for f, (a, b, c) in sorted(counts.items())]
    out["reliability"] = [{"family": f, "mean": mean(v), "min": min(v), "max": max(v), "seasons": len(v)}
                          for f, v in sorted(rel_all.items(), key=lambda kv: -mean(kv[1]))]
    return out


def roi_summary(bets):
    if not bets:
        return None
    r = [b["ret"] for b in bets]
    n = len(r)
    m = mean(r)
    sd = math.sqrt(sum((v - m) ** 2 for v in r) / max(n - 1, 1))
    return {"n": n, "roi": m, "roi_lo": m - 1.96 * sd / math.sqrt(n), "roi_hi": m + 1.96 * sd / math.sqrt(n),
            "hit": mean(b["win"] for b in bets), "avg_odds": mean(b["odds"] for b in bets),
            "avg_p": mean(b["p"] for b in bets)}


def bet(p, odds, win):
    return {"p": p, "odds": odds, "win": int(win), "ret": odds - 1 if win else -1.0}


def part_b(items):
    """Risk and reward of taking the price."""
    test = [it for it in items if it["g"]["season"] in SEASONS[2:]]
    bands = [(1.0, 1.3), (1.3, 1.6), (1.6, 2.0), (2.0, 3.0), (3.0, 5.0), (5.0, 1000)]
    out = {"bands": [], "value": [], "ou_bands": []}
    fav = defaultdict(list)
    ou_fav = defaultdict(list)
    for it in test:
        g, y = it["g"], it["y"]
        keys = ("home", "draw", "away")
        if g["avg1x2"]:
            i = max(range(3), key=lambda j: g["market"][j])
            o = g["avg1x2"][i]
            for lo, hi in bands:
                if lo <= o < hi:
                    fav[(lo, hi)].append(bet(g["market"][i], o, y[keys[i]]))
        if g["avgou"] and g["over"]:
            over = g["over"] >= 0.5
            o = g["avgou"][0 if over else 1]
            for lo, hi in bands:
                if lo <= o < hi:
                    ou_fav[(lo, hi)].append(bet(g["over"] if over else 1 - g["over"], o, y["goals_over_2.5"] == int(over)))
    for (lo, hi), b in sorted(fav.items()):
        out["bands"].append({"band": f"{lo:.2f}-{hi:.2f}" if hi < 100 else f"≥ {lo:.2f}", **roi_summary(b)})
    for (lo, hi), b in sorted(ou_fav.items()):
        out["ou_bands"].append({"band": f"{lo:.2f}-{hi:.2f}" if hi < 100 else f"≥ {lo:.2f}", **roi_summary(b)})
    # Value: probability above the price's implied probability by an edge.
    sources = {
        "Consenso del mercato (probabilità senza margine)": lambda it: it["g"]["market"],
        "Modello forza squadre (senza quote)": lambda it: [it["strength"][k] for k in ("home", "draw", "away")] if it["strength"] else None,
        "Motore: 80% mercato + 20% forza squadre": lambda it: ([.8 * a + .2 * it["strength"][k] for a, k in zip(it["g"]["market"], ("home", "draw", "away"))]
                                                              if it["strength"] else None),
    }
    for name, src in sources.items():
        for price in ("avg", "max"):
            for edge in (0.0, 0.03, 0.07):
                bets = []
                for it in test:
                    p = src(it)
                    odds = it["g"][f"{price}1x2"]
                    if not p or not odds:
                        continue
                    for i, k in enumerate(("home", "draw", "away")):
                        if p[i] * odds[i] - 1 > edge and odds[i] <= 10:
                            bets.append(bet(p[i], odds[i], it["y"][k]))
                out["value"].append({"market": "1X2", "source": name, "price": "media dei bookmaker" if price == "avg" else "migliore tra i bookmaker",
                                     "edge": edge, **(roi_summary(bets) or {"n": 0})})
    ou_sources = {
        "Consenso del mercato (probabilità senza margine)": lambda it: it["g"]["over"],
        "Modello forza squadre (senza quote)": lambda it: it["strength"]["total_ge_3"] if it["strength"] else None,
        "Motore: 80% mercato + 20% forza squadre": lambda it: (.8 * it["g"]["over"] + .2 * it["strength"]["total_ge_3"]) if it["strength"] and it["g"]["over"] else None,
    }
    for name, src in ou_sources.items():
        for price in ("avg", "max"):
            for edge in (0.0, 0.03, 0.07):
                bets = []
                for it in test:
                    p = src(it)
                    odds = it["g"][f"{price}ou"]
                    if p is None or not odds:
                        continue
                    for pi, o, win in ((p, odds[0], it["y"]["goals_over_2.5"]), (1 - p, odds[1], 1 - it["y"]["goals_over_2.5"])):
                        if pi * o - 1 > edge:
                            bets.append(bet(pi, o, win))
                out["value"].append({"market": "Over/Under 2.5", "source": name,
                                     "price": "media dei bookmaker" if price == "avg" else "migliore tra i bookmaker",
                                     "edge": edge, **(roi_summary(bets) or {"n": 0})})
    return out


def main():
    ROOT, OUT = sys.argv[2:4]
    games = load(ROOT)
    items = build(games)
    print("matches", len(games), "items", len(items), flush=True)
    rep = {"matches": len(games), "items": len(items),
           "per_season": {s: sum(1 for it in items if it["g"]["season"] == s) for s in SEASONS}}
    rep["part_b"] = part_b(items)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    rep["part_a"] = part_a(items)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
