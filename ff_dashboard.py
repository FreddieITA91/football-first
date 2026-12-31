"""Public FootballFirst dashboard (GitHub Pages) built from the private state checkout.

It only presents what the engine already stored and settled: every forecast (season replay kept in
dashboard/history.json of the state repository, plus every live forecast of checkpoint/shadow.sqlite3),
the matches of the current Rome day, and the comparison of outcomes with forecasts. It also fits a
statistical recalibration of the engine's probabilities on the settled forecasts and shows the AI
review stored in dashboard/ai-review.json. Both are proposals: nothing here changes a forecast or a
frozen parameter of the engine.

usage: python3 ff_dashboard.py STATE_DIR OUT_DIR [--now ISO]
Writes OUT_DIR/index.html (self-contained), OUT_DIR/data.json and OUT_DIR/version.txt.
"""
import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import ff_daily
import ff_daily_markets as ff_markets
import ff_daily_page as page
import ff_daily_cup as cup
import ff_daily_select as select
import ff_daily_autocal as autocal
import ff_daily_giocata as giocata

ROME = ZoneInfo("Europe/Rome")
COMP = {"CL": "Champions League", "EL": "Europa League", "ECL": "Conference League", "ELC": "Championship", "SB": "Serie B", "CI": "Coppa Italia",
        "FAC": "FA Cup", "FLC": "Carabao Cup", "CDR": "Copa del Rey", "DFB": "DFB-Pokal",
        "CDF": "Coupe de France", "TDP": "Taça de Portugal", "TDL": "Taça da Liga",
        "SCI": "Supercoppa Italiana",
        "PD": "LaLiga", "SA": "Serie A", "PL": "Premier League", "BL1": "Bundesliga", "FL1": "Ligue 1",
        "DED": "Eredivisie", "PPL": "Primeira Liga", "WC": "Mondiali", "EC": "Europei"}
SIDE = {"home": "1", "draw": "X", "away": "2"}
OUTCOMES = ("home", "draw", "away")
LIVE_FROM = "2026-12-09"  # First day of the live log; earlier history rows are the season replay.
TEMPLATE = Path(__file__).with_name("ff_dashboard.html")


# ---------------------------------------------------------------- engine rows

def calendar(ck):
    """Fixtures and club names from the archived football-data.org answers (latest answer wins)."""
    names, latest = {}, {}
    for p in sorted(Path(ck, "raw-fd").glob("*.json"), key=os.path.getmtime):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for m in doc.get("matches", []) if isinstance(doc, dict) else []:
            try:
                for s in ("homeTeam", "awayTeam"):
                    names[f"fd-{m[s]['id']}"] = m[s].get("shortName") or m[s]["name"]
                latest[f"fd-{m['id']}"] = m
            except (KeyError, TypeError):
                continue
    return names, latest


def blank(f, names):
    ko = ff_daily.stamp(f["kickoff"]).astimezone(ROME)
    home, away = names.get(f["home"], f["home"]), names.get(f["away"], f["away"])
    return {"id": f"{f['competition']}-{ko:%Y%m%d}-{home}-{away}", "match_id": f["match_id"], "origin": "none",
            "date": f"{ko:%Y-%m-%d}", "time": f"{ko:%H:%M}", "kickoff": f["kickoff"],
            "competition": COMP.get(f["competition"], f["competition"]), "home": home, "away": away,
            "p1": None, "px": None, "p2": None, "xg_home": None, "xg_away": None, "exp_corners": None,
            "exp_cards": None, "exp_shots": None, "exp_sot": None, "exp_split": None, "pick": None, "pick_key": None,
            "pick_side": None, "pick_family": None, "pick_p": None, "pick_base": None, "strong": None,
            "score": None, "verdict": "no_price", "odds": None, "min_odds": None, "patterns": "",
            "alternatives": "", "why": None, "alt": None, "top_scores": None, "applied": None, "issued": None, "first_pick": None, "market_p": None,
            "market_disagree": None, "score_ft": None, "corners": None, "cards": None, "shots": None,
            "sot": None, "hit": None, "pick_return": None, "play_return": None, "source": "", "analysis": None}


def why(c, threshold=None):
    """Why this market: probability, base rate, the market family's reliability and the score."""
    fam = c.get("family") or select.family(c["key"])
    return {"label": page.side_label(c["key"], c["side"]), "family": fam, "p": round(c["probability"], 3),
            "prud": round(c["prudent"], 3) if c.get("prudent") is not None else None, "base": round(c["base_rate"], 3), "reliability": select.PARAMS["reliability"].get(fam, 0.0),
            "score": round(c["score"], 4), "threshold": threshold, "key": c["key"], "side": c["side"]}


def market_prob(key, side, market):
    """De-margined price of a side from the market profile (1X2, double chance, over 2.5, BTTS)."""
    if not market:
        return None
    k = {"home": "home", "draw": "draw", "away": "away", "goals_over_2.5": "total_ge_3", "btts": "both_score"}.get(key)
    if k is None or not isinstance(market.get(k), (int, float)):
        return None
    p = market[k]
    return round(p if side == "yes" else 1 - p, 3)


def all_probabilities(markets):
    """Every market key's probability of one forecast (goals and the four count models)."""
    out = dict(markets.get("goals") or {}) if isinstance(markets.get("goals"), dict) else {}
    for k in FIELDS_KIND:
        if isinstance(markets.get(k), dict):
            out.update(markets[k].get("probabilities") or {})
    return {k: v for k, v in out.items() if isinstance(v, (int, float)) and 0 < v < 1}


def market_calibration(engine, results, min_n=20):
    """Per market key and the side the engine leaned to: how often that side landed against what it
    stated, over every settled live forecast (owner 2026-12-20: highlight the trustworthy figures)."""
    acc = {}
    for mid, p in engine.items():
        r = results.get(mid)
        if not r:
            continue
        truth = ff_daily.settled_truth(r["score"], r.get("tactical", []))
        for key, q in all_probabilities(p.get("markets") or {}).items():
            if key not in truth:
                continue
            side, stated = ("yes", q) if q >= .5 else ("no", 1 - q)
            landed = truth[key] if side == "yes" else 1 - truth[key]
            g = acc.setdefault(f"{key}|{side}", [0, 0.0, 0])
            g[0] += 1
            g[1] += stated
            g[2] += landed
    return {k: {"n": n, "pred": round(s / n, 3), "hit": round(h / n, 3)} for k, (n, s, h) in acc.items() if n >= min_n}


def combo_track(rows):
    """Combos shown so far, once the match is over: how often each landed against its corrected figure."""
    acc = {k: {"label": name, "shift": shift, "n": 0, "p": 0.0, "hit": 0} for k, (name, _, shift) in ff_markets.COMBOS.items()}
    for r in rows:
        if not r.get("combos") or not r.get("score_ft"):
            continue
        try:
            s, t = map(int, r["score_ft"].split("-"))
        except ValueError:
            continue
        for k, c in r["combos"].items():
            if k in acc:
                g = acc[k]
                g["n"] += 1
                g["p"] += c["p"]
                g["hit"] += int(ff_markets.COMBOS[k][1](s, t))
    return {k: {"label": g["label"], "shift": g["shift"], "n": g["n"],
                "p": round(g["p"] / g["n"], 3) if g["n"] else None,
                "hit": round(g["hit"] / g["n"], 3) if g["n"] else None} for k, g in acc.items()}


def track(rows, min_n=15):
    """Settled picks per market (key and side) and per family: how often each market landed.

    The page compares a pick's probability with its market's own record (owner 2026-12-20)."""
    out = {"market": {}, "family": {}}
    for r in rows:
        if r.get("hit") is None or r.get("pick_p") is None or r.get("origin") not in ("live", "replay"):
            continue
        for group, k in (("market", f"{r.get('pick_key')}|{r.get('pick_side')}" if r.get("pick_key") else None),
                         ("family", r.get("pick_family"))):
            if k:
                g = out[group].setdefault(k, [0, 0, 0.0])
                g[0] += 1
                g[1] += r["hit"]
                g[2] += r["pick_p"]
    return {grp: {k: {"n": n, "hit": round(h / n, 3), "pred": round(q / n, 3)} for k, (n, h, q) in d.items()
                  if grp == "family" or n >= min_n} for grp, d in out.items()}


def top_scores(lh, la, n=3):
    """The n most likely final scores from the expected goals (Dixon-Coles, as the engine)."""
    try:
        m = ff_markets.score_matrix(lh, la, -0.05)
    except (ValueError, TypeError):
        return None
    cells = sorted(((q, x, y) for x, row in enumerate(m) for y, q in enumerate(row)), reverse=True)[:n]
    return [[f"{x}-{y}", round(q, 3)] for q, x, y in cells]


def chosen(markets, prof):
    ch = (markets.get("selection") or {}).get("chosen")
    if ch:
        return ch["key"], ch["side"], ch
    return max(OUTCOMES, key=prof.get), "yes", None


def fill(row, p):
    profiles, applied, markets = p["profiles"], p["applied"], p["markets"]
    # The 1X2 shown is the one the pick and the goal markets use: the de-margined price when the
    # match has one (the frozen champion profile "base" stays in the profile table).
    applied = next((n for n in ("market_only", "market") if n in profiles), applied)
    prof = profiles[applied]
    sel = markets.get("selection") or {}
    goals = markets.get("goals") if isinstance(markets.get("goals"), dict) else {}
    lam = lambda k: round(-math.log(1 - goals[k]), 2) if 0 < goals.get(k, 0) < 1 else None
    tot = lambda k: round(sum(markets[k]["expected"]), 1) if isinstance(markets.get(k), dict) and markets[k].get("expected") else None
    row.update(p1=round(prof["home"], 3), px=round(prof["draw"], 3), p2=round(prof["away"], 3),
               xg_home=lam("home_over_0.5"), xg_away=lam("away_over_0.5"), exp_corners=tot("corners"),
               exp_cards=tot("cards"), exp_shots=tot("shots"), exp_sot=tot("sot"), applied=applied,
               exp_split={k: [round(v, 1) for v in markets[k]["expected"]] for k in ("corners", "cards", "shots", "sot")
                          if isinstance(markets.get(k), dict) and markets[k].get("expected")} or None,
               patterns=", ".join(page.PATTERN_LABEL.get(t, t) for t in sel.get("patterns", [])))
    key, side, ch = chosen(markets, prof)
    row.update(pick_key=key, pick_side=side)
    if row["xg_home"] and row["xg_away"]:
        row["top_scores"] = top_scores(row["xg_home"], row["xg_away"])
    # One alternative only, never a total-shots read (no longer picked, see ff_daily_select).
    alts = [a for a in sel.get("alternatives", []) if (a.get("family") or select.family(a["key"])) != "Tiri"]
    if ch:
        pr = sel.get("price") or {}
        row.update(pick=page.side_label(key, side), pick_family=ch["family"], pick_p=round(ch["probability"], 3),
                   pick_base=round(ch["base_rate"], 3), strong=int(bool(sel.get("strong"))),
                   pick_raw=round(ch.get("raw_probability", ch["probability"]), 3),
                   pick_prud=round(ch["prudent"], 3) if ch.get("prudent") is not None else None,
                   playable=sel.get("playable"),  # None before 2026-12-30: only the threshold counts.
                   score=round(ch["score"], 4), verdict=pr.get("verdict", "no_price"), odds=pr.get("odds"),
                   min_odds=round(pr["min_odds"], 2) if pr.get("min_odds") else None,
                   alternatives=" · ".join(f"{page.side_label(a['key'], a['side'])} {a['probability']:.0%}"
                                           for a in alts[:1]))
        row["why"] = why(ch, sel.get("threshold"))
        row["alt"] = why(alts[0]) if alts else None
        mk = profiles.get("market_only") or profiles.get("market")
        row["book_lines"] = sel.get("book_lines")
        row["combos"] = markets.get("combos") or None  # Combos to check on bet365 (owner 2026-12-21).
        row["lines"] = {k: round(v, 3) for k, v in all_probabilities(markets).items()
                        if not k.startswith(("multigol", "home_multigol", "away_multigol"))}
        row["count_v4"] = [k for k in FIELDS_KIND if (markets.get(k) or {}).get("model") == "v4"]
        row["count_odds"] = markets.get("count_odds") or None
        row["alts"] = [{**why(a), "market_p": market_prob(a["key"], a["side"], mk)} for a in alts[:3]]
        mv = sel.get("market_view")
        if mv:
            row.update(market_p=round(mv["probability"], 3), market_disagree=int(bool(mv["disagree"])))
        elif market_prob(key, side, mk) is not None:
            row["market_p"] = market_prob(key, side, mk)
    else:
        row.update(pick=SIDE[key], pick_family="1X2", pick_p=round(prof[key], 3),
                   min_odds=round(max(1 / prof[key] * 1.07, 1.30), 2))
    row["analysis"] = {
        "profiles": {n: {k: round(v, 3) for k, v in pr.items() if isinstance(v, (int, float))}
                     for n, pr in profiles.items()},
        "agreement": round((p.get("diagnostics") or {}).get("model_agreement", 0), 3) or None,
        "market_agreement": round((p.get("diagnostics") or {}).get("market_agreement", 0), 3) or None,
        "lineups": len([x for x in p.get("news_context", []) if x.get("kind") == "lineup"]),
        "teamsheet": teamsheet(p),
        "news": [x.get("summary") or x.get("kind") for x in p.get("news_context", [])][:6],
        "players": len(p.get("player_context") or []),
        "news_changes": bool(p.get("news_changes_probability") or p.get("player_changes_probability")),
        "threshold": round(sel["threshold"], 4) if isinstance(sel.get("threshold"), (int, float)) else None,
    }


def teamsheet(p):
    """Latest confirmed line-up and the reported absences of each side, from the forecast's news."""
    out = {}
    for side in ("home", "away"):
        news = [x for x in p.get("news_context", []) if x.get("team") == p.get(side)]
        lineup = [x for x in news if x.get("kind") == "lineup"]
        absent = sorted({x["summary"] for x in news if x.get("kind") in ("injury", "suspension") and x.get("summary")})
        if lineup or absent:
            out[side] = {"lineup": lineup[-1].get("summary") if lineup else None, "absent": absent[:12]}
    return out or None


def team_context(team, kickoff, results, fixtures, names):
    """Domestic table before kickoff (position, played, points, goal difference), last five results
    in any competition and the next match after this one."""
    done = sorted((r for r in results.values() if team in (r["home"], r["away"]) and ff_daily.stamp(r["kickoff"]) < kickoff),
                  key=lambda r: r["kickoff"])
    form = []
    for r in done[-5:]:
        s, t = r["score"] if r["home"] == team else r["score"][::-1]
        form.append("V" if s > t else "N" if s == t else "P")
    out = {"form": "".join(form) or None}
    league = [r for r in done if r["competition"] not in CUPS]
    if league:
        comp, season = league[-1]["competition"], league[-1]["season"]
        table = {}
        for r in results.values():
            if r["competition"] != comp or r["season"] != season or ff_daily.stamp(r["kickoff"]) >= kickoff:
                continue
            for me, other, (s, t) in ((r["home"], r["away"], r["score"]), (r["away"], r["home"], r["score"][::-1])):
                row = table.setdefault(me, [0, 0, 0])
                row[0] += 1; row[1] += 3 if s > t else s == t; row[2] += s - t
        order = sorted(table, key=lambda k: (-table[k][1], -table[k][2]))
        if team in table:
            out.update(table={"competition": COMP.get(comp, comp), "pos": order.index(team) + 1, "teams": len(order),
                              "played": table[team][0], "points": table[team][1], "gd": table[team][2]})
    nxt = sorted((f for f in fixtures if team in (f["home"], f["away"]) and ff_daily.stamp(f["kickoff"]) > kickoff),
                 key=lambda f: f["kickoff"])
    if nxt:
        f = nxt[0]; ko = ff_daily.stamp(f["kickoff"])
        other = f["away"] if f["home"] == team else f["home"]
        out["next"] = {"date": f"{ko.astimezone(ROME):%Y-%m-%d}", "days": (ko - kickoff).days,
                       "opponent": names.get(other, other), "home": f["home"] == team,
                       "competition": COMP.get(f["competition"], f["competition"])}
    return out


def first_pick(p):
    early = p.get("early")
    if not early:
        return None
    key, side, ch = chosen(early.get("markets") or {}, early["profiles"][early["applied"]])
    return page.side_label(key, side) if ch else SIDE[key]


def settle(row, results):
    r = results.get(row.get("match_id"))
    if not r:
        return
    s, t = r["score"]
    row["score_ft"] = f"{s}-{t}"
    truth = ff_daily.settled_truth(r["score"], r.get("tactical", []))
    for kind, field in (("corners", "corners"), ("cards", "cards"), ("shots", "shots"), ("sot", "shots_on_target")):
        v = ff_daily.stat_value(r.get("tactical", []), field)
        if v is not None:
            row[kind] = sum(v)
    if not row.get("pick_key") or row["pick_key"] not in truth:
        return  # Count market: waits for post-match statistics.
    y = truth[row["pick_key"]]
    row["hit"] = y if row.get("pick_side", "yes") == "yes" else 1 - y
    if row.get("first_key") in truth:  # Morning pick of a forecast revised before kickoff.
        f = truth[row["first_key"]]
        row["first_hit"] = f if row.get("first_side", "yes") == "yes" else 1 - f
    if row.get("odds"):
        row["pick_return"] = round(row["hit"] * row["odds"] - 1, 3)
        if row.get("verdict") == "play":
            row["play_return"] = row["pick_return"]


# ---------------------------------------------------------------- closing line value

# Priced markets and the position of each side in the stored consensus quote.
PRICED = {"home": ("1X2_FT", 0), "draw": ("1X2_FT", 1), "away": ("1X2_FT", 2), "btts": ("BTTS_FT", 0),
          "goals_over_1.5": ("OU15_FT", 0), "goals_over_2.5": ("OU25_FT", 0), "goals_over_3.5": ("OU35_FT", 0),
          **{f"corners_over_{x}": (f"CORNERS{x}_FT", 0) for x in (7.5, 8.5, 9.5, 10.5, 11.5)}}


def fair(decimal, index, side):
    """De-margined probability of one side of a quote (side "no" = every other outcome)."""
    inv = [1 / d for d in decimal]
    p = inv[index] / sum(inv)
    return p if side == "yes" else 1 - p


def clv(p, quotes):
    """Closing line value of the first pick of a forecast, or None when the market is not priced.

    Issue price: the latest consensus quote observed at or before the first forecast; closing
    price: the latest one before kickoff and after it (the pre-match odds read). Value is the
    closing fair probability over the issue one, minus 1: > 0 when the market moved to the pick.
    """
    early = p.get("early") or p
    key, side, _ = chosen(early.get("markets") or {}, early["profiles"][early["applied"]])
    if key not in PRICED:
        return None
    market, index = PRICED[key]
    issued, kickoff = ff_daily.stamp(early["issued"]), ff_daily.stamp(p["kickoff"])
    qs = sorted((ff_daily.stamp(q["observed_at"]), q["decimal"]) for q in quotes
                if q.get("market") == market and len(q.get("decimal") or []) > index)
    before = [q for q in qs if q[0] <= issued]
    after = [q for q in qs if issued < q[0] < kickoff]
    if not before or not after:
        return None
    a, b = fair(before[-1][1], index, side), fair(after[-1][1], index, side)
    return {"clv": round(b / a - 1, 4), "move": round(b - a, 4), "family": select.family(key)}


def revision_stats(rows):
    """Morning pick against the pick after the pre-match revision, on settled forecasts."""
    xs = [r for r in rows if r.get("first_hit") is not None and r.get("hit") is not None]
    if not xs:
        return {"n": 0}
    changed = [r for r in xs if (r["first_key"], r["first_side"]) != (r["pick_key"], r["pick_side"])]
    rate = lambda v: round(sum(v) / len(v), 4) if v else None
    return {"n": len(xs), "changed": len(changed),
            "first_hit": rate([r["first_hit"] for r in changed]), "revised_hit": rate([r["hit"] for r in changed]),
            "first_p": rate([r["first_p"] for r in changed if r.get("first_p") is not None]),
            "revised_p": rate([r["pick_p"] for r in changed if r.get("pick_p") is not None])}


KELLY_FRACTION, KELLY_CAP = 0.25, 0.05


def bankroll(rows):
    """Flat stake against fractional Kelly on the value picks ('play'), in settlement order.

    Kelly stake: a quarter of (p*o - 1)/(o - 1) of the current bank, at most 5%; p is the
    probability shown for the pick (after the live recalibration), o the price that was found.
    """
    xs = sorted((r for r in rows if r.get("verdict") == "play" and r.get("hit") is not None and r.get("odds")),
                key=lambda r: (r["date"], r["time"]))
    if not xs:
        return {"n": 0}
    flat, bank, peak_f, peak_k, dd_f, dd_k, staked = 0.0, 1.0, 0.0, 1.0, 0.0, 0.0, 0.0
    curve = []
    for r in xs:
        o, p = r["odds"], r["pick_p"]
        flat += r["hit"] * o - 1
        f = min(max((p * o - 1) / (o - 1), 0.0) * KELLY_FRACTION, KELLY_CAP)
        stake = bank * f
        staked += stake
        bank += stake * (r["hit"] * o - 1)
        peak_f, peak_k = max(peak_f, flat), max(peak_k, bank)
        dd_f, dd_k = max(dd_f, peak_f - flat), max(dd_k, (peak_k - bank) / peak_k)
        curve.append([r["date"], round(flat, 3), round(bank, 4)])
    return {"n": len(xs), "hit": round(sum(r["hit"] for r in xs) / len(xs), 4),
            "mean_odds": round(sum(r["odds"] for r in xs) / len(xs), 3),
            "flat": {"units": round(flat, 3), "roi": round(flat / len(xs), 4), "max_drawdown": round(dd_f, 3)},
            "kelly": {"bank": round(bank, 4), "roi": round((bank - 1) / staked, 4) if staked else None,
                      "max_drawdown": round(dd_k, 4), "fraction": KELLY_FRACTION, "cap": KELLY_CAP},
            "curve": curve}


def clv_summary(rows):
    xs = [r for r in rows if r.get("clv") is not None]
    if not xs:
        return {"n": 0}
    mean = lambda v: round(sum(v) / len(v), 4)
    fam = {}
    for r in xs:
        fam.setdefault(r["clv_family"], []).append(r["clv"])
    return {"n": len(xs), "mean": mean([r["clv"] for r in xs]), "positive": mean([r["clv"] > 0 for r in xs]),
            "move": mean([r["clv_move"] for r in xs]),
            "played": {"n": sum(r.get("verdict") == "play" for r in xs),
                       "mean": mean([r["clv"] for r in xs if r.get("verdict") == "play"]) if any(
                           r.get("verdict") == "play" for r in xs) else None},
            "families": {k: {"n": len(v), "mean": mean(v)} for k, v in sorted(fam.items())},
            "recent": [{"date": r["date"], "match": f"{r['home']} – {r['away']}", "pick": r.get("first_pick") or r["pick"],
                        "clv": r["clv"]} for r in sorted(xs, key=lambda r: (r["date"], r["time"]))[-15:]]}


# ---------------------------------------------------------------- engine health

def runs_history(fetch=None):
    """Recent runs of the engine workflow (public repository), or None outside GitHub Actions."""
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo and fetch is None:
        return None
    url = f"https://api.github.com/repos/{repo}/actions/workflows/autonomous-shadow.yml/runs?per_page=60"

    def get(u):
        if fetch is not None:
            return fetch(u)
        req = urllib.request.Request(u, headers={"Accept": "application/vnd.github+json",
                                                 **({"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"}
                                                    if os.environ.get("GITHUB_TOKEN") else {})})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read(2_000_000))
    try:
        runs = []
        for x in get(url)["workflow_runs"]:
            if x.get("status") != "completed":
                continue
            run = {"at": x["created_at"], "event": x["event"], "conclusion": x["conclusion"]}
            if x["conclusion"] not in ("success", "skipped", "cancelled") and sum(
                    "jobs" in r for r in runs) < 10:  # Which part failed: engine or page publication.
                try:
                    jobs = get(f"https://api.github.com/repos/{repo}/actions/runs/{x['id']}/jobs")["jobs"]
                    run["jobs"] = sorted({j["name"] for j in jobs if j.get("conclusion") == "failure"})
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            runs.append(run)
        if os.environ.get("CYCLE_RESULT") == "failure":  # This run: its engine job already failed.
            runs.insert(0, {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            "event": os.environ.get("EVENT", ""), "conclusion": "failure", "jobs": ["private-cycle"]})
        return runs
    except (OSError, ValueError, KeyError, TypeError):
        return None


def engine_failed(run):
    """A failed run counts against the engine unless only the page jobs failed."""
    jobs = run.get("jobs")
    return run["conclusion"] not in ("success", "skipped", "cancelled") and (
        not jobs or any(not j.startswith("dashboard") for j in jobs))


def health(ck, runs, now):
    """Last engine cycle, source status and failed runs (only failures and their count reach the version)."""
    try:
        h = json.loads(Path(ck, "autonomous-health.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        h = {}
    feeds = {}
    for name, f in (h.get("feeds") or {}).items():
        if not isinstance(f, dict):
            continue
        cups = f.get("cups") if isinstance(f.get("cups"), dict) else None
        feeds[SOURCE_LABEL.get(name, name)] = {
            "status": f.get("status"), "errors": f.get("errors") or [],
            "used": f.get("used_today"), "budget": f.get("budget"),
            "cups": {"status": cups.get("status"), "fixtures": cups.get("fixtures"), "results": cups.get("results"),
                     "errors": cups.get("errors") or []} if cups else None}
    out = {"cycle": {k: h.get(k) for k in ("state", "phase", "started_at", "completed_at", "calendar_count",
                                            "predictions_added", "missing_or_partial_competitions")},
           "feeds": feeds, "runs": None}
    if runs is not None:
        day = [r for r in runs if ff_daily.stamp(r["at"]) >= now - timedelta(hours=24)]
        fails = [{**r, "part": "motore" if engine_failed(r) else "pubblicazione della pagina" if r.get("jobs")
                  else "non determinato"} for r in runs if r["conclusion"] not in ("success", "skipped", "cancelled")]
        streak = 0
        for r in runs:  # Newest first: engine failures in a row.
            if r["conclusion"] == "cancelled" or (r["conclusion"] not in ("success", "skipped") and not engine_failed(r)):
                continue
            if r["conclusion"] in ("success", "skipped"):
                break
            streak += 1
        out["runs"] = {"day_total": len(day), "day_failed": sum(engine_failed(r) for r in day),
                       "day_page_failed": sum(r["conclusion"] not in ("success", "skipped", "cancelled")
                                              and not engine_failed(r) for r in day),
                       "failures": fails[:10], "streak": streak}
    return out


def cup_calendar(ck):
    """Cup fixtures and club names read from Bzzoiro and TheSportsDB (their state files)."""
    names, fixtures = {}, []
    for file in ("bsd-state.json", "tsdb-state.json"):
        try:
            state = json.loads(Path(ck, file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        names.update(state.get("names") or {})
        fixtures += state.get("cup_calendar") or []
    return names, fixtures


def rows_from_state(state, now):
    ck = Path(state, "checkpoint")
    names, latest = calendar(ck)
    cup_names, cup_fixtures = cup_calendar(ck)
    names.update({k: v for k, v in cup_names.items() if k not in names})
    hist_file = Path(state, "dashboard", "history.json")
    rows = json.loads(hist_file.read_text(encoding="utf-8")) if hist_file.is_file() else []
    for r in rows:
        r.setdefault("origin", "none" if r["date"] >= LIVE_FROM and r.get("pick") is None else "replay")
    rules = json.loads(Path(state, "config", "source-policy.json").read_text(encoding="utf-8"))
    db = sqlite3.connect(f"file:{ck / 'shadow.sqlite3'}?mode=ro", uri=True)
    try:
        results = ff_daily.known_results(db, ff_daily.policy(rules), now, 1)[0]
        quotes = {}
        for (body,) in db.execute("select body from evidence where kind='market'"):
            try:
                q = json.loads(body)
                quotes.setdefault(q["match_id"], []).append(q)
            except (ValueError, KeyError, TypeError):
                continue
        engine = {}
        for mid, body in db.execute("select id, body from forecasts"):
            try:
                engine[mid] = json.loads(body)
            except ValueError:
                continue
    finally:
        db.close()

    added, teams = {}, {}
    for mid, p in engine.items():
        f = {k: p[k] for k in ("match_id", "competition", "season", "home", "away", "kickoff")}
        row = blank(f, names)
        teams[row["id"]] = f
        try:
            fill(row, p)
        except (KeyError, TypeError, ValueError):
            continue
        when = datetime.fromisoformat(p["issued"]).astimezone(ROME)
        row.update(origin="live", issued=p["issued"], first_pick=first_pick(p))
        if p.get("early"):
            e = p["early"]
            fk, fs, fch = chosen(e.get("markets") or {}, e["profiles"][e["applied"]])
            row.update(first_key=fk, first_side=fs,
                       first_p=round(fch["probability"], 3) if fch else round(e["profiles"][e["applied"]][fk], 3))
        try:
            c = clv(p, quotes.get(mid, []))
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            c = None
        if c:
            row.update(clv=c["clv"], clv_move=c["move"], clv_family=c["family"])
        rev = f" · rivisto prima della partita (prima: {row['first_pick']})" if row["first_pick"] else ""
        row["source"] = f"Motore live (pronostico emesso {when:%d/%m %H:%M}{rev})"
        added[row["id"]] = row

    # Matches of the current Rome day (and the next 36 hours) without an engine forecast.
    skips = {}
    try:
        daily = json.loads(Path(ck, "daily.json").read_text(encoding="utf-8"))
        for reason, ids in (daily.get("skips") or {}).items():
            for i in ids if isinstance(ids, list) else []:
                skips[i] = page.SKIP_LABEL.get(reason, reason)
    except (OSError, ValueError):
        daily = {}
    have = {r.get("match_id") for r in rows} | set(engine)
    for mid, m in latest.items():
        try:
            ko = ff_daily.stamp(m["utcDate"])
        except (KeyError, ValueError):
            continue
        if not (now - timedelta(hours=12) <= ko <= now + timedelta(hours=36)) or mid in have:
            continue
        if m.get("status") in ("POSTPONED", "CANCELLED", "SUSPENDED"):
            continue
        f = {"match_id": mid, "competition": m["competition"]["code"], "home": f"fd-{m['homeTeam']['id']}",
             "away": f"fd-{m['awayTeam']['id']}", "kickoff": m["utcDate"]}
        row = blank(f, names)
        teams[row["id"]] = f
        row["source"] = "Nessun pronostico del motore" + (f": {skips[mid]}" if mid in skips else
                                                           " (in attesa del giro delle 8:00 o storico insufficiente)") + "."
        added[row["id"]] = row
    for f in cup_fixtures:  # Cups from Bzzoiro and TheSportsDB: same rule as the Football-Data.org calendar.
        try:
            ko = ff_daily.stamp(f["kickoff"])
        except (KeyError, ValueError):
            continue
        if (not (now - timedelta(hours=12) <= ko <= now + timedelta(hours=36)) or f["match_id"] in have
                or f.get("status") != "SCHEDULED"):
            continue
        row = blank(f, names)
        teams[row["id"]] = f
        row["source"] = "Nessun pronostico del motore" + (f": {skips[f['match_id']]}" if f["match_id"] in skips else
                                                           " (calendario di coppa; pronostico dal giro delle 8:00)") + "."
        added[row["id"]] = row

    rows[:] = [r for r in rows if r["id"] not in added] + list(added.values())
    # Table, form and next match for the recent and coming matches (details panel).
    fixtures = [{"home": f"fd-{m['homeTeam']['id']}", "away": f"fd-{m['awayTeam']['id']}", "kickoff": m["utcDate"],
                 "competition": m["competition"]["code"]} for m in latest.values()
                if m.get("status") in ("SCHEDULED", "TIMED") and m.get("homeTeam", {}).get("id")]
    fixtures += [f for f in cup_fixtures if f.get("status") == "SCHEDULED"]
    for rid, f in teams.items():
        ko = ff_daily.stamp(f["kickoff"])
        if now - timedelta(days=3) <= ko:
            try:
                added[rid]["context"] = {side: team_context(f[side], ko, results, fixtures, names) for side in ("home", "away")}
            except (KeyError, TypeError, ValueError):
                pass
    for r in rows:
        if r["origin"] in ("live", "manual", "none"):
            r.setdefault("pick_key", None)
            settle(r, results)
        if r.get("pick_p") is not None:
            r["no_bet"] = int(r["pick_p"] < select.no_bet_threshold(r.get("pick_family")) or r.get("playable") is False)
        if r.get("hit") is not None and r.get("odds") and r.get("pick_return") is None:
            r["pick_return"] = round(r["hit"] * r["odds"] - 1, 3)  # Replay rows stored only play_return.
    rows.sort(key=lambda r: (r["date"], r["time"], r["competition"], r["home"]))
    return rows, daily, engine, results


# ---------------------------------------------------------------- recalibration

def logit(p):
    p = min(1 - 1e-6, max(1e-6, p))
    return math.log(p / (1 - p))


def sigmoid(x):
    return 1 / (1 + math.exp(-max(-700, min(700, x))))


def fit_platt(pairs, penalty=4.0):
    """Ridge logistic recalibration y ~ sigmoid(a + b*logit(p)), shrunk toward identity (a=0, b=1)."""
    x = [logit(p) for p, _ in pairs]
    y = [h for _, h in pairs]
    a, b = 0.0, 1.0
    for _ in range(200):
        q = [sigmoid(a + b * t) for t in x]
        w = [v * (1 - v) for v in q]
        g0 = sum(v - z for v, z in zip(q, y)) + penalty * a
        g1 = sum((v - z) * t for v, z, t in zip(q, y, x)) + penalty * (b - 1)
        h0 = sum(w) + penalty
        h1 = sum(v * t for v, t in zip(w, x))
        h2 = sum(v * t * t for v, t in zip(w, x)) + penalty
        det = h0 * h2 - h1 * h1
        if det <= 0:
            break
        da, db = (h2 * g0 - h1 * g1) / det, (h0 * g1 - h1 * g0) / det
        a, b = a - da, b - db
        if max(abs(da), abs(db)) < 1e-10:
            break
    return a, b


def scores(pairs, f=lambda p: p):
    n = len(pairs) or 1
    brier = sum((f(p) - h) ** 2 for p, h in pairs) / n
    ll = -sum(math.log(min(1 - 1e-9, max(1e-9, f(p) if h else 1 - f(p)))) for p, h in pairs) / n
    return round(brier, 4), round(ll, 4)


def bins(pairs, edges=(0, .5, .55, .6, .65, .7, .75, .8, .85, .9, 1.01)):
    out = []
    for lo, hi in zip(edges, edges[1:]):
        sub = [(p, h) for p, h in pairs if lo <= p < hi]
        if sub:
            out.append({"lo": lo, "hi": min(hi, 1), "n": len(sub), "pred": round(sum(p for p, _ in sub) / len(sub), 3),
                        "obs": round(sum(h for _, h in sub) / len(sub), 3)})
    return out


def temperature(rows):
    """Single temperature T for the 1X2 probabilities: p_i ∝ p_i^(1/T), by log loss (grid)."""
    data = []
    for r in rows:
        if r.get("p1") and r.get("score_ft"):
            try:
                s, t = map(int, r["score_ft"].split("-"))
            except ValueError:
                continue
            data.append(((r["p1"], r["px"], r["p2"]), 0 if s > t else 1 if s == t else 2))
    if len(data) < 30:
        return None

    def loss(T):
        tot = 0.0
        for ps, k in data:
            w = [max(1e-9, p) ** (1 / T) for p in ps]
            tot -= math.log(w[k] / sum(w))
        return tot / len(data)

    grid = [round(0.6 + 0.02 * i, 2) for i in range(61)]
    best = min(grid, key=loss)
    brier = lambda T: sum(sum(((max(1e-9, p) ** (1 / T)) / sum(max(1e-9, q) ** (1 / T) for q in ps) - (j == k)) ** 2
                              for j, p in enumerate(ps)) for ps, k in data) / len(data)
    return {"n": len(data), "T": best, "logloss_before": round(loss(1.0), 4), "logloss_after": round(loss(best), 4),
            "brier_before": round(brier(1.0), 4), "brier_after": round(brier(best), 4),
            "draw_pred": round(sum(ps[1] for ps, _ in data) / len(data), 3),
            "draw_obs": round(sum(k == 1 for _, k in data) / len(data), 3),
            "home_pred": round(sum(ps[0] for ps, _ in data) / len(data), 3),
            "home_obs": round(sum(k == 0 for _, k in data) / len(data), 3)}


def raw_p(r):
    """Probability before the live recalibration (season replay rows were never recalibrated)."""
    return r.get("pick_raw") or r["pick_p"]


def family_shifts(rows, a, b, k=30):
    """Per-family logit shift on the Platt residuals, shrunk towards 0 with k pseudo-picks."""
    fam, out = {}, []
    for r in rows:
        fam.setdefault(r.get("pick_family") or "?", []).append(r)
    for name, L in sorted(fam.items(), key=lambda x: -len(x[1])):
        n = len(L)
        raw = sum(raw_p(r) for r in L) / n
        pred = sum(sigmoid(a + b * logit(raw_p(r))) for r in L) / n
        obs = sum(r["hit"] for r in L) / n
        out.append({"family": name, "n": n, "pred": round(raw, 3), "pred_platt": round(pred, 3), "obs": round(obs, 3),
                    "logit_shift": round((logit(min(.99, max(.01, obs))) - logit(pred)) * n / (n + k), 3),
                    "brier": scores([(raw_p(r), r["hit"]) for r in L])[0]})
    return out


def recalibration(rows, engine, results):
    settled = [r for r in rows if r.get("hit") is not None and r.get("pick_p")]
    settled.sort(key=lambda r: (r["date"], r["time"]))
    pairs = [(raw_p(r), r["hit"]) for r in settled]
    current = select.RECALIBRATION
    out = {"n": len(pairs), "current": current}
    if len(pairs) < 20:
        return out
    a, b = fit_platt(pairs)
    cut = int(len(pairs) * 0.7)
    a_tr, b_tr = fit_platt(pairs[:cut])
    test = pairs[cut:]
    out["platt"] = {"a": round(a, 4), "b": round(b, 4),
                    "in_sample": {"before": scores(pairs), "after": scores(pairs, lambda p: sigmoid(a + b * logit(p)))},
                    "holdout": {"n": len(test), "fit_on": cut, "a": round(a_tr, 4), "b": round(b_tr, 4),
                                "before": scores(test),
                                "after": scores(test, lambda p: sigmoid(a_tr + b_tr * logit(p)))}}
    out["bins"] = bins(pairs)
    # Same groups of picks, moved to their recalibrated probability.
    out["bins_after"] = [{**g, "pred": round(sum(sigmoid(a + b * logit(p)) for p, _ in sub) / len(sub), 3)}
                         for g in out["bins"]
                         for sub in [[(p, h) for p, h in pairs if g["lo"] <= p < (g["hi"] if g["hi"] < 1 else 1.01)]]]
    families = family_shifts(settled, a, b)
    out["families"] = families
    fs = {f["family"]: f["logit_shift"] for f in families}
    full = lambda r, a_, b_, f_: sigmoid(a_ + b_ * logit(raw_p(r)) + f_.get(r.get("pick_family"), 0.0))
    fs_tr = {f["family"]: f["logit_shift"] for f in family_shifts(settled[:cut], a_tr, b_tr)}
    out["combined"] = {"in_sample": scores([(full(r, a, b, fs), r["hit"]) for r in settled]),
                       "holdout": scores([(full(r, a_tr, b_tr, fs_tr), r["hit"]) for r in settled[cut:]])}
    # Pick threshold: the lowest probability bucket from which picks beat their own prediction and,
    # where prices exist, return >= 0 at the price the engine saw.
    priced = [r for r in settled if r.get("pick_return") is not None]
    ladder = []
    for th in (0.5, 0.55, 0.6, 0.65, 0.7):
        sub = [r for r in settled if r["pick_p"] >= th]
        pr = [r for r in priced if r["pick_p"] >= th]
        if sub:
            ladder.append({"min_p": th, "n": len(sub), "hit": round(sum(r["hit"] for r in sub) / len(sub), 3),
                           "pred": round(sum(r["pick_p"] for r in sub) / len(sub), 3), "priced": len(pr),
                           "roi": round(sum(r["pick_return"] for r in pr) / len(pr), 3) if pr else None})
    out["ladder"] = ladder
    strong = {}
    for v in (0, 1):
        sub = [r for r in settled if (r.get("strong") or 0) == v]
        if sub:
            strong[str(v)] = {"n": len(sub), "hit": round(sum(r["hit"] for r in sub) / len(sub), 3),
                              "pred": round(sum(r["pick_p"] for r in sub) / len(sub), 3)}
    out["strong"] = strong
    out["temperature_1x2"] = temperature([r for r in rows if r["origin"] in ("replay", "live")])
    # Engine profiles (live forecasts only): 1X2 Brier of every profile on settled matches.
    prof = {}
    for mid, p in engine.items():
        res = results.get(mid)
        if not res:
            continue
        s, t = res["score"]
        k = "home" if s > t else "draw" if s == t else "away"
        for name, pr in p.get("profiles", {}).items():
            if all(o in pr for o in OUTCOMES):
                prof.setdefault(name, []).append(sum((pr[o] - (o == k)) ** 2 for o in OUTCOMES))
    out["profiles"] = {n: {"n": len(v), "brier": round(sum(v) / len(v), 4)} for n, v in prof.items()}
    # Drift: last 60 settled picks against the whole record.
    last = pairs[-60:]
    out["recent"] = {"n": len(last), "hit": round(sum(h for _, h in last) / len(last), 3),
                     "pred": round(sum(p for p, _ in last) / len(last), 3)}
    # Proposed parameters (engine): applied only after review, never automatically.
    best_prof = min(out["profiles"].items(), key=lambda x: x[1]["brier"])[0] if out["profiles"] else None
    good = [x for x in ladder if x["hit"] >= x["pred"] - 0.01]
    cur = current or {"a": 0.0, "b": 1.0, "family_shift": {}}
    proposals = [
        {"param": "Calibrazione probabilità del pick (Platt)",
         "current": f"a = {cur['a']:+.3f}, b = {cur['b']:.3f}" + (f" (in uso dal {current['version']})" if current else " (identità)"),
         "proposed": f"a = {a:+.3f}, b = {b:.3f}",
         "effect": f"Brier fuori campione {out['platt']['holdout']['before'][0]} → {out['platt']['holdout']['after'][0]}"},
        {"param": "Soglia minima di probabilità del pick", "current": "nessuna (tetto 75%)",
         "proposed": f"≥ {good[0]['min_p']:.0%}" if good else "nessuna soglia migliora",
         "effect": (f"{good[0]['n']} pick, centrati {good[0]['hit']:.0%} vs attesi {good[0]['pred']:.0%}" if good else "")},
    ]
    t = out["temperature_1x2"]
    if t and t["logloss_before"] - t["logloss_after"] < 0.001:
        proposals.append({"param": "Temperatura 1X2", "current": "T = 1.00", "proposed": "invariata",
                          "effect": f"probabilità 1X2 già calibrate (T ottimale {t['T']:.2f} su {t['n']} partite)"})
    elif t:
        proposals.append({"param": "Temperatura 1X2", "current": "T = 1.00", "proposed": f"T = {t['T']:.2f}",
                          "effect": f"log loss {t['logloss_before']} → {t['logloss_after']} su {t['n']} partite"})
    for f in families[:8]:
        now_shift = cur.get("family_shift", {}).get(f["family"], 0.0)
        if abs(f["logit_shift"]) >= 0.05 or now_shift:
            proposals.append({"param": f"Correzione famiglia «{f['family']}» (dopo Platt)",
                              "current": f"{now_shift:+.2f} logit", "proposed": f"{f['logit_shift']:+.2f} logit",
                              "effect": f"{f['n']} pick: dopo Platt attesi {f['pred_platt']:.0%}, centrati {f['obs']:.0%}"})
    if best_prof:
        n_prof = out["profiles"][best_prof]["n"]
        proposals.append({"param": "Profilo 1X2 applicato (partite live)", "current": "base",
                          "proposed": best_prof if n_prof >= 20 else "invariato",
                          "effect": f"«{best_prof}» ha il Brier migliore ({out['profiles'][best_prof]['brier']}) su {n_prof} "
                                    + ("partite" if n_prof >= 20 else "partite: servono almeno 20 partite live per decidere")})
    out["proposals"] = proposals
    return out


# ---------------------------------------------------------------- coverage

SOURCE_LABEL = {"football-data-org": "football-data.org", "football-data-co-uk": "football-data.co.uk",
                "api-football": "API-Football", "bzzoiro-sports-data": "Bzzoiro",
                "thesportsdb": "TheSportsDB"}
CUPS = {*cup.CUPS, "WC", "EC"}
# Competitions the user follows that no source covers yet, and where they could come from.
WANTED = {"EL": "Bzzoiro (gratis, già in uso) la elenca; football-data.org dal piano Standard",
          "ECL": "Bzzoiro (gratis, già in uso) la elenca"}


def coverage(state, daily, rows):
    """Which competitions each active source feeds, from the reviewed policy and the live configuration."""
    try:
        policy = json.loads(Path(state, "config", "source-policy.json").read_text(encoding="utf-8"))
        config = json.loads(Path(state, "config", "autonomous.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    active = {}
    for src in policy.get("sources", []):
        name = src.get("provider")
        comps = set(src.get("competitions") or [])
        if name == "football-data-org" and not config.get("use_football_data"):
            continue
        if name == "football-data-co-uk":
            comps &= set((config.get("fdcouk_odds") or {}).get("competitions") or [])
        if name == "api-football":
            comps &= set((config.get("api_football") or {}).get("competitions") or [])
        if name == "bzzoiro-sports-data":
            bsd = config.get("bsd") or {}
            comps &= set(bsd.get("competitions") or []) | set(bsd.get("cups") or [])
        if name == "thesportsdb":
            comps &= set((config.get("thesportsdb") or {}).get("cups") or [])
        uses = set(src.get("uses") or [])
        if name == "football-data-co-uk" and not (config.get("fdcouk_odds") or {}).get("results"):
            uses -= {"result", "tactical"}
        only = None
        if name == "bzzoiro-sports-data":  # Calendar and results only for the cups it lists itself.
            only = set((config.get("bsd") or {}).get("cups") or [])
        if comps:
            active[name] = {"uses": uses, "competitions": comps, "calendar_only": only}

    def role(use):
        def sources_for(code):
            return [SOURCE_LABEL.get(n, n) for n, a in active.items()
                    if use in a["uses"] and code in a["competitions"]
                    and not (use in ("fixture", "result") and a["calendar_only"] is not None
                             and code not in a["calendar_only"])]
        return sources_for
    fixture, result, market, news, tactical = (role(u) for u in ("fixture", "result", "market", "news", "tactical"))
    targets = list(config.get("target_competitions") or [])
    scanned, partial = set(daily.get("fully_scanned") or []), set(daily.get("missing_or_partial_competitions") or [])
    out = []
    for code in targets + [c for c in WANTED if c not in targets]:
        name = COMP.get(code, code)
        picks = [r for r in rows if r.get("competition") == name and r.get("pick")]
        done = [r for r in picks if r.get("hit") is not None]
        if code in select.PARAMS["base_rates"]:
            model = "completo: tutti i mercati, parametri stimati su 2024-25 e 2025-26"
        elif select.frozen_rates(code):
            model = "completo: calendario da Bzzoiro, frequenze storiche della Serie A (test su 10 stagioni)"
        elif code in cup.CUPS:
            model = "profilo di coppa: forza dei club dai loro campionati (dalle quote se il club non è coperto); mercati gol e 1X2"
        elif fixture(code):
            model = "solo gol e 1X2, frequenze derivate dai risultati (servono 10 partite)"
        else:
            model = "—"
        out.append({"code": code, "name": name, "kind": "coppa" if code in CUPS else "campionato",
                    "covered": bool(fixture(code)), "fixture": fixture(code), "result": result(code),
                    "market": market(code), "news": news(code), "tactical": tactical(code), "model": model,
                    "scan": "ok" if code in scanned else "parziale" if code in partial else "–",
                    "picks": len(picks), "settled": len(done),
                    "hit": round(sum(r["hit"] for r in done) / len(done), 3) if done else None,
                    "note": WANTED.get(code) if not fixture(code) else None})
    return {"competitions": out, "sources": {SOURCE_LABEL.get(n, n): sorted(a["competitions"]) for n, a in active.items()},
            "inactive": [SOURCE_LABEL.get(s["provider"], s["provider"]) for s in policy.get("sources", [])
                         if s.get("provider") not in active]}


# ---------------------------------------------------------------- output

FIELDS_KIND = ("corners", "cards", "shots", "sot")


def alternative(row, p):
    """The likeliest combo of the leg's match above the leg's probability, to play instead when bet365 pays
    at least its minimum odds (owner 2026-12-22). Combos have no real price, so the bet itself stays."""
    better = [(c["p"], k, c) for k, c in (row.get("combos") or {}).items() if c.get("p", 0) > p]
    if not better:
        return None
    _, key, c = max(better)
    hit = None
    try:
        s, t = map(int, row["score_ft"].split("-"))
        hit = int(ff_markets.COMBOS[key][1](s, t))
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    return {"key": key, "label": c["label"], "p": c["p"], "min_odds": c["min_odds"], "hit": hit}


def bets(state, rows, results):
    """Bet of the day per day, settled, with the virtual bankroll after each (owner 2026-12-21)."""
    data = giocata.load(Path(state, "checkpoint"))
    if not data:
        return None
    by_mid = {r.get("match_id"): r for r in rows if r.get("match_id")}
    out, cap, series = [], giocata.START, []
    for day in sorted(data["days"]):
        e = data["days"][day]
        st = giocata.settle(e, results)
        cap = round(cap + st["profit"], 2)
        legs = []
        for leg, hit, alt_hit in zip(e.get("legs") or [], st["hits"], st["alt_hits"]):
            r = by_mid.get(leg["match_id"]) or {}
            legs.append({**{k: leg[k] for k in ("p", "odds", "book", "main", "ev", "family")},
                         "label": page.side_label(leg["key"], leg["side"]), "home": r.get("home", "?"),
                         "away": r.get("away", "?"), "competition": r.get("competition") or leg.get("competition"),
                         "time": r.get("time"), "id": r.get("id"), "score": r.get("score_ft"), "hit": hit,
                         "alt": ({**leg["alt"], "hit": alt_hit} if leg.get("alt") else alternative(r, leg["p"]))})
        out.append({**{k: e.get(k) for k in ("day", "p", "odds", "ev", "stake", "risk", "kind", "value", "reason", "note", "pool",
                                              "best_seen", "candidates", "rebuilt", "bankroll_before")},
                    "legs": legs, "status": st["status"], "profit": st["profit"], "bankroll": cap})
        if e.get("legs"):
            series.append([day, cap])
    return {"start": giocata.START, "days": out, "series": series, "alt_track": giocata.alt_track(data["days"], results)}


def safe_bets(state, rows, results):
    try:
        return bets(state, rows, results)
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return None


def build(state, out_dir, now, runs=None):
    auto = autocal.load(Path(state, "checkpoint"))
    autocal.apply(auto)  # Thresholds of the weekly live recalibration (owner 2026-12-21).
    rows, daily, engine, results = rows_from_state(state, now)
    try:
        mcal = market_calibration(engine, results)
    except (KeyError, TypeError, ValueError):
        mcal = {}
    runs = runs_history() if runs is None else runs
    ai_file = Path(state, "dashboard", "ai-review.json")
    ai = json.loads(ai_file.read_text(encoding="utf-8")) if ai_file.is_file() else None
    data = {"generated_at": now.isoformat(), "today": now.astimezone(ROME).strftime("%Y-%m-%d"),
            "engine_day": daily.get("day"), "engine_generated_at": daily.get("generated_at"),
            "scanned": daily.get("fully_scanned", []), "partial": daily.get("missing_or_partial_competitions", []),
            "rows": rows, "recalibration": recalibration(rows, engine, results), "ai_review": ai,
            "track": track(rows), "combo_track": combo_track(rows), "giocata": safe_bets(state, rows, results), "market_cal": mcal, "no_bet": select.NO_BET, "no_bet_family": select.no_bet_thresholds(),
            "autocal": {"enabled": select.auto_enabled(), "shift": autocal.active_shift(auto),
                        "thresholds": (auto or {}).get("thresholds") or {},
                        "combos": {k: {"label": v[0], "prior": v[2], "now": ff_markets.combo_shift(k)}
                                   for k, v in ff_markets.COMBOS.items()},
                        "history": ((auto or {}).get("history") or [])[-12:]},
            "total_rho": ff_markets.TOTAL_RHO, "max_pick": round(1 / select.MIN_QUOTE, 3), "max_edge": select.MAX_EDGE, "value_margin": select.PARAMS["value_rule"]["margin"],
            "prudence": {k: v["points"] for k, v in select.PARAMS["prudence"]["groups"].items()},
            "count_v4": {k: {"size": v["size"], "total_size": v["total_size"], "checked": v["checked"]}
                         for k, v in select.PARAMS["count_v4"]["models"].items()},
            "nb_size": {k: v["size"] for k, v in select.PARAMS["count_models"].items() if k in FIELDS_KIND},
            "coverage": coverage(state, daily, rows), "clv": clv_summary(rows),
            "revisions": revision_stats(rows), "bankroll": bankroll(rows),
            "health": health(Path(state, "checkpoint"), runs, now)}
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    template = TEMPLATE.read_text(encoding="utf-8")
    # Run counts change every ten minutes: only failures make a new version (and a new deploy).
    stable = {**data, "generated_at": None, "health": {**data["health"], "runs": {
        k: v for k, v in (data["health"]["runs"] or {}).items() if k in ("failures", "streak")}}}
    version = hashlib.sha256((json.dumps(stable, ensure_ascii=False, sort_keys=True)
                              + template).encode()).hexdigest()[:16]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    html = template.replace("/*__DATA__*/null", body.replace("</", "<\\/")).replace("__VERSION__", version)
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "data.json").write_text(body, encoding="utf-8")
    (out / "version.txt").write_text(version + "\n", encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return {"rows": len(rows), "live": sum(r["origin"] == "live" for r in rows),
            "settled": sum(r.get("hit") is not None for r in rows), "version": version}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("state")
    ap.add_argument("out")
    ap.add_argument("--now")
    a = ap.parse_args(argv)
    now = datetime.fromisoformat(a.now) if a.now else datetime.now(timezone.utc)
    print(json.dumps(build(a.state, a.out, now)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
