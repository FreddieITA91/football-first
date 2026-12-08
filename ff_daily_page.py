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
               "FL1": "Ligue 1", "DED": "Eredivisie", "PPL": "Primeira Liga", "ELC": "Championship",
               "CL": "Champions League", "EL": "Europa League", "ECL": "Conference League",
               "WC": "Mondiali", "EC": "Europei"}
SKIP_LABEL = {"not_eligible": "già iniziate, finite o non programmate",
              "insufficient_verified_history": "storico verificato insufficiente e nessuna quota",
              "deferred_prematch_window": "più di 36 ore al calcio d'inizio (pronostico rinviato)",
              "already_issued": "pronostico già emesso", "stale_fixture": "calendario non aggiornato",
              "reported_finished": "risultato già riportato", "fixture_conflict": "fonti in disaccordo",
              "market_only_forecast": "emesse solo dalla quota",
              "revision_unavailable": "revisione non possibile (resta la prima stima)"}
SHOWN_GOALS = ("goals_over_1.5", "goals_over_3.5", "multigol_1-3", "multigol_2-4",
               "home_over_0.5", "home_over_1.5", "away_over_0.5", "away_over_1.5")
SHOWN_CORNERS = ("corners_over_8.5", "corners_over_9.5", "corners_over_10.5",
                 "home_corners_over_4.5", "away_corners_over_4.5")
SHOWN_CARDS = ("cards_over_3.5", "cards_over_4.5", "home_cards_over_1.5", "away_cards_over_1.5")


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


def market_label(key):
    side = {"home": "Casa", "away": "Ospite"}
    parts = key.split("_")
    if parts[0] == "goals":
        return f"Over {parts[-1]} gol"
    if parts[0] == "multigol":
        return f"Multigol {parts[1]}"
    if parts[0] in side and parts[1] == "over":
        return f"{side[parts[0]]} over {parts[2]} gol"
    if parts[0] in ("corners", "cards"):
        return f"Over {parts[-1]} {'angoli' if parts[0] == 'corners' else 'cartellini'}"
    if parts[0] in side:
        kind = "angoli" if parts[1] == "corners" else "cartellini"
        return f"{side[parts[0]]} over {parts[-1]} {kind}"
    return key


def market_rows(markets):
    rows = []
    goals = (markets or {}).get("goals") or {}
    for key in SHOWN_GOALS:
        if key in goals:
            rows.append((market_label(key), goals[key]))
    for kind, shown in (("corners", SHOWN_CORNERS), ("cards", SHOWN_CARDS)):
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
    e = p.get("early")
    if e:
        a = e["profiles"][e["applied"]]
        lines += ["", f"_Rivisto il {local(p['issued']):%d/%m %H:%M} con dati più aggiornati. Prima stima "
                      f"({local(e['issued']):%d/%m %H:%M}): 1 {pct(a['home'])} · X {pct(a['draw'])} · "
                      f"2 {pct(a['away'])}, pick {OUTCOME_LABEL.get(e['pick'], '?')}._"]
    m = p.get("markets") or {}
    notes = []
    for kind, word in (("corners", "angoli"), ("cards", "cartellini")):
        if m.get(kind):
            mh, ma = m[kind]["expected"]
            notes.append(f"{word} attesi {mh:.1f}–{ma:.1f}")
    if p.get("market"):
        notes.append("quota di mercato usata: sì")
    if notes:
        lines += ["", "_" + "; ".join(notes) + "_"]
    return lines + [""]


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
           "La quota equa è 1/probabilità, senza margine del bookmaker.", ""]
    out += ["## Prossime partite", ""]
    if upcoming:
        out += ["| Ora | Competizione | Partita | 1 | X | 2 | Pick | Over 2.5 | Goal |",
                "|---|---|---|---|---|---|---|---|---|"]
        for p in upcoming:
            a = p["profiles"][p["applied"]]
            out.append(f"| {local(p['kickoff']):%d/%m %H:%M} | {p['competition']} | {match_name(p, names)} | "
                       f"{pct(a['home'])} | {pct(a['draw'])} | {pct(a['away'])} | "
                       f"**{OUTCOME_LABEL.get(p.get('pick'), '?')}**{' ↻' if p.get('early') else ''} | {pct(a.get('total_ge_3'))} | {pct(a.get('both_score'))} |")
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
