"""Readable forecast page (PRONOSTICI.md) written next to daily.json after each cycle.

The page only presents what the cycle already stored: model probabilities, the
profile applied and the recent scores. It is a private shadow record, not betting
advice, and it never changes a forecast.
"""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

PAGE = "PRONOSTICI.md"
ZONE = ZoneInfo("Europe/Rome")
MAX_RAW = 4 * 1024 * 1024
OUTCOME_LABEL = {"home": "1", "draw": "X", "away": "2"}
COMPETITION = {"PL": "Premier League", "PD": "LaLiga", "SA": "Serie A", "BL1": "Bundesliga",
               "FL1": "Ligue 1", "DED": "Eredivisie", "PPL": "Primeira Liga", "ELC": "Championship", "SB": "Serie B", "CI": "Coppa Italia",
               "FAC": "FA Cup", "FLC": "Carabao Cup", "CDR": "Copa del Rey", "DFB": "DFB-Pokal",
               "CDF": "Coupe de France", "TDP": "Taça de Portugal", "TDL": "Taça da Liga",
               "SCI": "Supercoppa Italiana",
               "CL": "Champions League", "EL": "Europa League", "ECL": "Conference League",
               "WC": "Mondiali", "EC": "Europei"}
SKIP_LABEL = {"not_eligible": "già iniziate, finite o non programmate",
              "insufficient_verified_history": "storico verificato insufficiente e nessuna quota",
              "deferred_prematch_window": "più di 36 ore al calcio d'inizio (pronostico rinviato)",
              "already_issued": "pronostico già emesso", "stale_fixture": "calendario non aggiornato",
              "reported_finished": "risultato già riportato", "fixture_conflict": "fonti in disaccordo",
              "market_only_forecast": "emesse solo dalla quota",
              "cup_profile_forecast": "di coppa, emesse dal profilo di campionato (senza quota)",
              "revision_unavailable": "revisione non possibile (resta la prima stima)",
              "deferred_schedule": "in attesa del giro delle 8:00",
              "awaiting_lineups": "in attesa delle formazioni ufficiali"}
SHOWN_GOALS = ("goals_over_1.5", "goals_over_3.5", "multigol_1-3", "multigol_2-4",
               "home_over_0.5", "home_over_1.5", "away_over_0.5", "away_over_1.5")
SHOWN_CORNERS = ("corners_over_8.5", "corners_over_9.5", "corners_over_10.5",
                 "home_corners_over_4.5", "away_corners_over_4.5")
SHOWN_CARDS = ("cards_over_3.5", "cards_over_4.5", "home_cards_over_1.5", "away_cards_over_1.5")
SHOWN_SHOTS = ("shots_over_22.5", "shots_over_24.5", "home_shots_over_11.5", "away_shots_over_11.5")
SHOWN_SOT = ("sot_over_7.5", "sot_over_8.5", "home_sot_over_3.5", "away_sot_over_3.5")


def team_names(folder):
    """Club names from the stored football-data.org payloads; ids stay as they are without one."""
    names = {}
    raw = Path(folder) / "raw-fd"
    if not raw.is_dir() or raw.is_symlink():
        return names
    for path in sorted(raw.glob("*.json")):
        try:
            if path.is_symlink() or path.stat().st_size > MAX_RAW:
                continue
            payload = json.loads(path.read_text(encoding="utf-8"))
            for match in payload.get("matches", []) if isinstance(payload, dict) else []:
                for side in ("homeTeam", "awayTeam"):
                    team = match.get(side) or {}
                    name = team.get("shortName") or team.get("name")
                    if type(team.get("id")) is int and isinstance(name, str) and name.strip():
                        names[f"fd-{team['id']}"] = " ".join(name.split())[:40].replace("|", "/")
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return names


def pct(p):
    return "—" if p is None else f"{100 * p:.0f}%"


def fair(p):
    return "—" if not p or p <= 0 else f"{1 / p:.2f}"


def local(stamp):
    return datetime.fromisoformat(stamp).astimezone(ZONE)


def match_name(p, names):
    return f"{names.get(p.get('home'), p.get('home', '?'))} – {names.get(p.get('away'), p.get('away', '?'))}"


COUNT_WORD = {"corners": "angoli", "cards": "cartellini", "shots": "tiri totali", "sot": "tiri in porta"}
PATTERN_LABEL = {"balanced": "equilibrata", "clear_favourite": "favorito netto", "open": "da gol",
                 "locked": "bloccata", "nervous": "nervosa (molti cartellini attesi)",
                 "calm": "tranquilla (pochi cartellini attesi)", "foul_heavy": "fallosa",
                 "shot_dominance": "una squadra domina nei tiri", "many_corners": "tanti angoli attesi"}


def market_label(key):
    side = {"home": "Casa", "away": "Ospite"}
    parts = key.split("_")
    if key in OUTCOME_LABEL:
        return OUTCOME_LABEL[key]
    if key == "btts":
        return "Goal"
    if parts[0] == "goals":
        return f"Over {parts[-1]} gol"
    if parts[0] == "multigol":
        return f"Multigol {parts[1]}"
    if parts[0] in side and parts[1] == "over":
        return f"{side[parts[0]]} over {parts[2]} gol"
    if parts[0] in side and parts[1] == "multigol":
        return f"{side[parts[0]]} multigol {parts[2]}"
    if parts[0] in COUNT_WORD:
        return f"Over {parts[-1]} {COUNT_WORD[parts[0]]} partita"
    if parts[0] in side and parts[1] in COUNT_WORD:
        return f"{side[parts[0]]} over {parts[-1]} {COUNT_WORD[parts[1]]}"
    return key


def careful(c):
    """Prudent probability of a read (ff_daily_select.prudent), or the calculated one of older forecasts."""
    return c["prudent"] if c.get("prudent") is not None else c["probability"]


def calc(c):
    return f" (prudente; calcolata {pct(c['probability'])})" if c.get("prudent") is not None else ""


def side_label(key, side):
    """Label of one side of a binary market: 'no' of an outcome is the double chance."""
    if side == "yes":
        return market_label(key)
    if key in OUTCOME_LABEL:
        return {"home": "X2", "draw": "12", "away": "1X"}[key]
    if key == "btts":
        return "No goal"
    label = market_label(key)
    if " over " in label or label.startswith("Over"):
        return label.replace("Over", "Under").replace(" over ", " under ")
    # "Casa multigol 2-3" no -> "Casa NON multigol 2-3" (the team scores 0-1 or 4+).
    for team in ("Casa ", "Ospite "):
        if label.startswith(team):
            return team + "NON " + label[len(team):]
    return "NON " + label[0].lower() + label[1:]


def price_text(price):
    if not price:
        return "—"
    if price["verdict"] == "play":
        return f"sì, quota {price['odds']:.2f}"
    if price["verdict"] == "no_value":
        return f"no, quota {price['odds']:.2f} bassa"
    return f"no quota (min. {price['min_odds']:.2f})"


def selection_lines(sel):
    """Chosen market, readability, match type and price check, in plain Italian."""
    if not sel:
        return []
    lines = [""]
    if sel.get("patterns"):
        lines.append("**Tipo di partita:** " + ", ".join(PATTERN_LABEL.get(t, t) for t in sel["patterns"]) + ".")
    c = sel.get("chosen")
    if not c:
        return lines
    read = ("lettura forte" if sel["strong"] else
            "partita poco leggibile: nessun mercato supera la soglia di segnale")
    lines.append(f"**Mercato più leggibile:** {side_label(c['key'], c['side'])} · probabilità {pct(careful(c))}{calc(c)} "
                 f"(media di lega {pct(c['base_rate'])}) · quota equa {fair(c['probability'])} · {read}.")
    alts = [f"{side_label(a['key'], a['side'])} {pct(careful(a))}" for a in sel.get("alternatives", [])]
    if alts:
        lines.append("_Poi: " + "; ".join(alts) + "._")
    price = sel.get("price") or {}
    if price.get("verdict") == "play":
        lines.append(f"**Quota:** {price['odds']:.2f} ({price['bookmaker']}) contro una minima di {price['min_odds']:.2f}: "
                     f"il premio copre il rischio (valore atteso {100 * price['edge']:+.0f}%). Giocabile secondo il criterio.")
    elif price.get("verdict") == "no_value":
        lines.append(f"**Quota:** {price['odds']:.2f} ({price['bookmaker']}), sotto la minima di {price['min_odds']:.2f}: "
                     "il premio non ripaga il rischio. Solo pronostico, nessuna giocata.")
    elif price:
        lines.append(f"**Quota:** non presente nei feed del sistema. Avrebbe senso solo da {price['min_odds']:.2f} in su; "
                     "senza una quota verificata resta solo pronostico.")
    view = sel.get("market_view")
    if view:
        say = ("motore e mercato non concordano: pronostico da prendere con cautela" if view["disagree"]
               else "motore e mercato concordano")
        lines.append(f"**Mercato:** {pct(view['probability'])} per lo stesso esito ({view['bookmaker']}), {say}.")
    alt = price.get("value_alternative")
    if alt:
        lines.append(f"_Quota con valore su un altro esito: {side_label(alt['key'], alt['side'])} a {alt['odds']:.2f} "
                     f"({alt['bookmaker']}), probabilità {pct(alt['probability'])}, minima {alt['min_odds']:.2f}._")
    return lines


def market_rows(markets):
    rows = []
    goals = (markets or {}).get("goals") or {}
    for key in SHOWN_GOALS:
        if key in goals:
            rows.append((market_label(key), goals[key]))
    for kind, shown in (("corners", SHOWN_CORNERS), ("cards", SHOWN_CARDS), ("shots", SHOWN_SHOTS),
                        ("sot", SHOWN_SOT)):
        block = (markets or {}).get(kind)
        if block:
            for key in shown:
                if key in block["probabilities"]:
                    rows.append((market_label(key), block["probabilities"][key]))
    return rows


def forecast_section(p, names):
    applied = p["profiles"][p["applied"]]
    kick = local(p["kickoff"])
    lines = [f"### {match_name(p, names)}",
             f"{COMPETITION.get(p['competition'], p['competition'])} · {kick:%d/%m %H:%M} · "
             f"profilo `{p['applied']}` · emesso {local(p['issued']):%d/%m %H:%M}", "",
             "| Esito | Probabilità | Quota equa |", "|---|---|---|"]
    for k in ("home", "draw", "away"):
        mark = " ◀" if p.get("pick") == k else ""
        lines.append(f"| {OUTCOME_LABEL[k]}{mark} | {pct(applied[k])} | {fair(applied[k])} |")
    lines.append(f"| Over 2.5 | {pct(applied.get('total_ge_3'))} | {fair(applied.get('total_ge_3'))} |")
    lines.append(f"| Goal (BTTS) | {pct(applied.get('both_score'))} | {fair(applied.get('both_score'))} |")
    extra = market_rows(p.get("markets"))
    if extra:
        lines += ["", "| Mercato | Probabilità | Quota equa |", "|---|---|---|"]
        lines += [f"| {name} | {pct(v)} | {fair(v)} |" for name, v in extra]
    lines += selection_lines((p.get("markets") or {}).get("selection"))
    e = p.get("early")
    if e:
        a = e["profiles"][e["applied"]]
        lines += ["", f"_Rivisto il {local(p['issued']):%d/%m %H:%M} con dati più aggiornati. Prima stima "
                      f"({local(e['issued']):%d/%m %H:%M}): 1 {pct(a['home'])} · X {pct(a['draw'])} · "
                      f"2 {pct(a['away'])}, pick {OUTCOME_LABEL.get(e['pick'], '?')}._"]
    lines += prematch_lines(p, names)
    m = p.get("markets") or {}
    notes = []
    for kind, word in (("corners", "angoli"), ("cards", "cartellini"), ("shots", "tiri"), ("sot", "tiri in porta")):
        if m.get(kind):
            mh, ma = m[kind]["expected"]
            notes.append(f"{word} attesi {mh:.1f}–{ma:.1f}")
    if p.get("market"):
        notes.append("quota di mercato usata: sì")
    if notes:
        lines += ["", "_" + "; ".join(notes) + "_"]
    return lines + [""]


def prematch_lines(p, names):
    """Pre-match check: official lineups, absences and the odds change since the morning."""
    check = p.get("prematch")
    if not check:
        return []
    out = ["", "**Controllo pre-partita**"]
    shift = check.get("odds_shift")
    if shift:
        moves = [f"{OUTCOME_LABEL[k]} {d*100:+.1f} punti" for k, d in zip(("home", "draw", "away"), shift)]
        drops = [OUTCOME_LABEL[k] for k in check.get("odds_drops", [])]
        rises = [OUTCOME_LABEL[k] for k in check.get("odds_rises", [])]
        flags = ([f"quota in calo su {', '.join(drops)}"] if drops else []) + (
                 [f"quota in salita su {', '.join(rises)}"] if rises else [])
        note = " — " + "; ".join(flags) if flags else " — nessun movimento rilevante"
        out.append(f"- Quote dalla mattina (probabilità senza margine): {' · '.join(moves)}{note}.")
    else:
        out.append("- Quote: nessun confronto possibile con la mattina.")
    news = p.get("news_context") or []
    for n in news:
        if n.get("kind") == "lineup":
            out.append(f"- Formazione {names.get(n['team'], n['team'])}: {n['summary']}")
    absent = [n for n in news if n.get("kind") in ("injury", "suspension")]
    if absent:
        out.append("- Assenti: " + "; ".join(f"{names.get(n['team'], n['team'])}: {n['summary']}"
                                            for n in absent[:12]))
    if not check.get("lineups"):
        out.append("- Formazioni ufficiali non disponibili al momento del controllo.")
    out.append("- Il pick " + ("è cambiato." if check.get("pick_changed") else "non è cambiato."))
    return out


def render(report, forecasts, names, now):
    """Markdown page: upcoming forecasts, recent settled matches and the running scores."""
    stamp = now.astimezone(ZONE)
    upcoming = sorted((p for p in forecasts.values()
                       if datetime.fromisoformat(p["kickoff"]) >= now - timedelta(hours=2)),
                      key=lambda p: (p["kickoff"], p["match_id"]))
    out = ["# Pronostici FootballFirst", "",
           f"Aggiornato il {stamp:%d/%m/%Y alle %H:%M} (ora italiana) · profilo attivo `{report.get('active_profile')}` · "
           f"partite valutate finora: {report.get('scored_history', 0)}", "",
           "> Probabilità del modello in modalità shadow privata. Non sono consigli di scommessa. "
           "La quota equa è 1/probabilità, senza margine del bookmaker. \"Giocata: sì\" vuol dire solo che "
           "la migliore quota trovata supera la quota minima del criterio rischio/premio (quota equa più un "
           "margine di sicurezza). Nel test su 2017-2026 (circa 20.000 partite) nessuna regola sulla quota ha dato "
           "un guadagno affidabile: la giocata segnata è sperimentale e il sistema ne tiene il saldo qui sotto.", ""]
    out += ["## Prossime partite", ""]
    if upcoming:
        out += ["| Ora | Competizione | Partita | 1 | X | 2 | Pick | Over 2.5 | Goal | Mercato più leggibile | Giocata |",
                "|---|---|---|---|---|---|---|---|---|---|---|"]
        for p in upcoming:
            a = p["profiles"][p["applied"]]
            sel = (p.get("markets") or {}).get("selection") or {}
            c = sel.get("chosen")
            chosen = "—" if not c else f"{side_label(c['key'], c['side'])} {pct(careful(c))}{'' if sel['strong'] else ' (debole)'}"
            out.append(f"| {local(p['kickoff']):%d/%m %H:%M} | {p['competition']} | {match_name(p, names)} | "
                       f"{pct(a['home'])} | {pct(a['draw'])} | {pct(a['away'])} | "
                       f"**{OUTCOME_LABEL.get(p.get('pick'), '?')}**{' ↻' if p.get('early') else ''} | {pct(a.get('total_ge_3'))} | "
                       f"{pct(a.get('both_score'))} | {chosen} | {price_text(sel.get('price'))} |")
        out += ["", "## Dettaglio per partita", ""]
        for p in upcoming:
            out += forecast_section(p, names)
    else:
        out += ["Nessun pronostico aperto. Il sistema emette un pronostico per le partite di oggi e di domani, "
                "al primo ciclo nelle 36 ore prima del calcio d'inizio, e lo rivede una volta nelle ultime 12 ore.", ""]
    skips = {k: n for k, n in (report.get("skips") or {}).items() if k != "revised"}
    if (report.get("skips") or {}).get("revised"):
        out += [f"Pronostici rivisti in questo ciclo: {report['skips']['revised']} (↻ in tabella).", ""]
    if skips:
        out += ["Partite di oggi e domani non pronosticate: " +
                "; ".join(f"{n} {SKIP_LABEL.get(k, k)}" for k, n in sorted(skips.items())) + ".", ""]
    out += ["## Ultimi risultati (7 giorni)", ""]
    settled = [r for day in sorted(report.get("recent_days", {}), reverse=True)
               for r in report["recent_days"][day].get("settled", [])]
    if settled:
        out += ["| Data | Partita | Risultato | Pick | Esito | Brier |", "|---|---|---|---|---|---|"]
        for r in sorted(settled, key=lambda r: r["kickoff"], reverse=True):
            p = forecasts.get(r["match_id"], {})
            hit = "✅" if r["pick"] == r["outcome"] else "❌"
            out.append(f"| {local(r['kickoff']):%d/%m} | {match_name(p, names) if p else r['match_id']} | "
                       f"{r['score'][0]}-{r['score'][1]} | {OUTCOME_LABEL.get(r['pick'], '?')} | {hit} | "
                       f"{r['losses'][r['applied']]['brier']:.3f} |")
        out.append("")
    else:
        out += ["Nessuna partita pronosticata è ancora stata valutata.", ""]
    out += ["## Andamento", ""]
    graded = [r for r in settled]
    if graded:
        hits = sum(r["pick"] == r["outcome"] for r in graded)
        brier = sum(r["losses"][r["applied"]]["brier"] for r in graded) / len(graded)
        out.append(f"- Ultimi 7 giorni: {hits}/{len(graded)} pick corretti, Brier 1X2 medio {brier:.3f} "
                   "(0.667 = tirare a caso, più basso è meglio).")
    rev = report.get("revisions") or {}
    if rev.get("settled"):
        out.append(f"- Revisioni valutate: {rev['settled']}. Brier prima stima {rev['early_brier']:.3f}, "
                   f"dopo revisione {rev['revised_brier']:.3f}; pick cambiati {rev['pick_changed']}, "
                   f"corretti {rev['early_hits']} → {rev['revised_hits']}.")
    sel = report.get("selection") or {}
    if sel.get("settled"):
        line = (f"- Mercato più leggibile: preso {sel['hits']}/{sel['settled']}; "
                f"con lettura forte {sel['strong_hits']}/{sel['strong']}.")
        if sel["plays"]:
            line += f" Giocate segnate: {sel['plays']}, saldo {sel['play_return']:+.2f} unità."
        out.append(line)
    families = (report.get("secondary_markets") or {}).get("by_family") or {}
    for name, row in sorted(families.items()):
        out.append(f"- Mercati {name}: Brier medio {row['brier']:.4f} su {row['sample']} previsioni.")
    if not graded and not families:
        out.append("- Ancora nessun dato valutato.")
    return "\n".join(out) + "\n"


def write(folder, text):
    folder = Path(folder)
    fd, temp = tempfile.mkstemp(prefix=".page-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, folder / PAGE)
    finally:
        Path(temp).unlink(missing_ok=True)
