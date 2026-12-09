"""Freeze the engine's market-selection parameters from two seasons, check them once on the next.

Train: 2024-25 and 2025-26. Check: 2026-27 to date, with the parameters frozen exactly as the
engine will use them (league base rates fixed from train, not season-to-date).

usage: python -I learn_params.py CODE_DIR DATA_ROOT OUT_PARAMS_JSON OUT_CHECK_JSON
"""
import json
import sys
from collections import defaultdict
from statistics import mean

import big_eval as be

TRAIN, CHECK = ("2425", "2526"), ("2627",)


def table(cases):
    acc = defaultdict(lambda: [[0, 0.0, 0] for _ in range(10)])
    for P, y in cases:
        for k, p in P.items():
            if k in y:
                b = acc[k][min(int(p * 10), 9)]
                b[0] += 1
                b[1] += p
                b[2] += y[k]
    return {k: [round((hit + 10 * (sp / n)) / (n + 10), 4) if n else None for n, sp, hit in bins]
            for k, bins in sorted(acc.items())}


def apply(tab, k, p):
    row = tab.get(k)
    v = row[min(int(p * 10), 9)] if row else None
    return p if v is None else min(max(v, 0.01), 0.99)


def main():
    root, out_params, out_check = sys.argv[2:5]
    items = be.build(be.load(root))
    train = [it for it in items if it["g"]["season"] in TRAIN]
    check = [it for it in items if it["g"]["season"] in CHECK]
    half = len(train) // 2
    m_half, m_full = be.CountModels(train[:half]), be.CountModels(train)
    # League base rates per market, from train.
    base = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for it in train:
        for k, v in it["y"].items():
            base[it["g"]["comp"]][k][0] += v
            base[it["g"]["comp"]][k][1] += 1
    rates = {c: {k: round((a + 1) / (n + 2), 4) for k, (a, n) in sorted(d.items())} for c, d in sorted(base.items())}

    def cands(it, P, tab):
        out = []
        for k, p in P.items():
            if k not in it["y"]:
                continue
            pc, b, y = apply(tab, k, p), rates[it["g"]["comp"]].get(k, 0.5), it["y"][k]
            out.append({"key": k, "family": be.family(k), "pc": pc, "b": b, "y": y, "s": (pc - b) ** 2,
                        "gain": (b - y) ** 2 - (pc - y) ** 2, "conf": max(pc, 1 - pc), "hit": int((pc >= .5) == bool(y))})
        return out
    tab_a = table([({**it["P"], **m_half.markets(it, 2)[0]}, it["y"]) for it in train[:half]])
    prom, earn = defaultdict(float), defaultdict(float)
    for it in train[half:]:
        groups = defaultdict(list)
        for x in cands(it, {**it["P"], **m_half.markets(it, 2)[0]}, tab_a):
            groups[x["family"]].append(x)
        for f, xs in groups.items():
            top = max(xs, key=lambda x: x["s"])
            prom[f] += top["s"]
            earn[f] += top["gain"]
    rel = {f: round(max(earn[f] / prom[f], 0.0), 4) for f in sorted(prom)}
    full = [(it, m_full.markets(it, 2)) for it in train]
    tab = table([({**it["P"], **P}, it["y"]) for it, (P, _) in full])
    scores = []
    for it, (P, _) in full:
        scores.append(max(x["s"] * rel.get(x["family"], 0.0) for x in cands(it, {**it["P"], **P}, tab)))
    strong = be.quantile(scores, 0.8)
    th = be.pattern_rules([be.features(it, exp) for it, (_, exp) in full])
    priors = {}
    for stat in ("corners", "cards", "shots", "sot", "fouls"):
        v = [it["g"]["stats"][stat] for it in train if stat in it["g"]["stats"]]
        priors[stat] = [round(mean(x[0] for x in v), 3), round(mean(x[1] for x in v), 3)]
    params = {"trained_on": "football-data.co.uk 2024-25 + 2025-26, SA PL BL1 DED PD FL1",
              "train_matches": len(train),
              "count_models": {k: {"beta": [round(b, 5) for b in m_full.beta[k]], "size": round(m_full.size[k], 3)}
                               for k in m_full.beta},
              "features": ["intercept", "home", "own_for", "opponent_against", "cross_own_for",
                           "cross_opponent_against", "market_log_ratio"],
              "priors": priors, "reliability": rel, "strong_score": strong,
              "patterns": th, "base_rates": rates, "calibration": tab}
    with open(out_params, "w", encoding="utf-8") as f:
        json.dump(params, f, ensure_ascii=False, indent=1, sort_keys=True)
    # One check on 2026-27 with everything frozen.
    picked, one, strong_p = [], [], []
    for it in check:
        P, _ = m_full.markets(it, 2)
        c = cands(it, {**it["P"], **P}, tab)
        for x in c:
            x["score"] = x["s"] * rel.get(x["family"], 0.0)
        best = max(c, key=lambda x: x["score"])
        picked.append(best)
        one.append(max((x for x in c if x["family"] == "1X2"), key=lambda x: x["pc"]))
        if best["score"] >= strong:
            strong_p.append(best)
    rep = {"check_matches": len(check), "picked": be.summarise(picked), "one_x_two": be.summarise(one),
           "strong": be.summarise(strong_p), "reliability": rel, "strong_score": strong}
    with open(out_check, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print(json.dumps(rep, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
