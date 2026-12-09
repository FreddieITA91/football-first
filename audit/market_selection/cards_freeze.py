"""Reduced cards model v3 (v2 + team-wide cards own/provoked, balance, season progress):
rolling check 2017-18..2026-27 and frozen parameters from 2024-25 + 2025-26, checked on 2026-27.
usage: python -I cards_freeze.py CODE_DIR DATA_ROOT OUT_JSON"""
import json, sys
from statistics import mean
import big_eval as be
import cards_eval as ce

KEEP = list(range(7)) + [7, 8, 9, 15]


def reduce(items):
    for it in items:
        for r in it["rows"]:
            r["x4"] = [r["x3"][j] for j in KEEP]


def brier(test, fits):
    out = {}
    for name, (beta, size, field) in fits.items():
        acc = []
        for it in test:
            p, _ = ce.probs(it, beta, size, field)
            acc += [(p[k] - y) ** 2 for k, y in it["y"].items()]
        out[name] = mean(acc)
    out["base"] = mean((it["b"][k] - y) ** 2 for it in test for k, y in it["y"].items())
    return out


def main():
    root, out = sys.argv[2:4]
    items = ce.build(be.load(root))
    reduce(items)
    rolling = []
    for i in range(2, len(be.SEASONS)):
        train = [it for it in items if it["g"]["season"] in be.SEASONS[i - 2:i]]
        test = [it for it in items if it["g"]["season"] == be.SEASONS[i]]
        fits = {f: (*ce.fit(train, f), f) for f in ("x", "x3", "x4")}
        rolling.append({"season": be.SEASONS[i], **brier(test, fits)})
        print(rolling[-1], flush=True)
    train = [it for it in items if it["g"]["season"] in ("2425", "2526")]
    check = [it for it in items if it["g"]["season"] == "2627"]
    beta, size = ce.fit(train, "x4")
    b2, s2 = ce.fit(train, "x")
    rep = {"rolling": rolling, "frozen": {"beta": [round(b, 5) for b in beta], "size": round(size, 3)},
           "check": brier(check, {"v2": (b2, s2, "x"), "v3": (beta, size, "x4")}), "check_matches": len(check)}
    json.dump(rep, open(out, "w", encoding="utf-8"), indent=1)
    print(rep["frozen"], rep["check"], len(check))


if __name__ == "__main__":
    main()
