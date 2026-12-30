"""Telegram notifications of the dashboard: strong forecasts, their revisions, a daily report.

Owner 2026-12-20: only strong picks (⭐ and at or above the no-bet threshold) are sent when
issued or revised; every match of the day is in one report after the 23:55 results run.

Usage: python3 ff_notify.py <published data.json> <new data.json>
Compares the page that is live with the one about to be published, so it needs no state of
its own. Secrets FF_TELEGRAM_TOKEN and FF_TELEGRAM_CHAT (environment footballfirst-shadow);
without them, or without a previous page, it sends nothing. Never prints message contents.
"""
import html
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

LIMIT = 3800  # Telegram allows 4096 characters per message.


def shown(r):
    """The prudent probability when the forecast has it (from 2026-12-30), else the calculated one."""
    return r["pick_prud"] if r.get("pick_prud") is not None else r.get("pick_p")


def pct(p):
    return f"{p * 100:.0f}%" if isinstance(p, (int, float)) else "–"


def esc(text):
    return html.escape(str(text if text is not None else ""), quote=False)


def live_rows(data):
    return {r["id"]: r for r in data.get("rows", []) if r.get("origin") == "live"}


def day_label(iso):
    d = date.fromisoformat(iso)
    return f"{DAYS[d.weekday()]} {d.day:02d}/{d.month:02d}"


DAYS = ("lun", "mar", "mer", "gio", "ven", "sab", "dom")
LINE = "━━━━━━━━━━━━━━"


def stake(r):
    """Price line: the bet at its odds, or the minimum odds that would make it worth playing."""
    if r.get("verdict") == "play" and r.get("odds"):
        return f"💶 <b>GIOCATA</b> a {r['odds']:.2f}"
    if r.get("odds"):
        return f"💶 Quota {r['odds']:.2f} · sotto la minima {r['min_odds']:.2f}" if r.get("min_odds") else \
            f"💶 Quota {r['odds']:.2f}"
    return f"💶 Giocabile da quota <b>{r['min_odds']:.2f}</b>" if r.get("min_odds") else ""


def card(r, head=True):
    """One match as a block of short labelled lines."""
    lines = [f"🕘 <b>{esc(r['time'])}  {esc(r['home'])} – {esc(r['away'])}</b>"] if head else []
    star = " ⭐" if r.get("strong") else ""
    base = f" <i>(base {pct(r['pick_base'])})</i>" if r.get("pick_base") is not None else ""
    lines.append(f"🎯 <b>{esc(r['pick'])}</b> · {pct(shown(r))}{base}{star}")
    fav = max(r.get("p1") or 0, r.get("p2") or 0)
    if r.get("p1") is not None and .45 <= fav < .6:  # Ten seasons: these matches return the least.
        lines.append("🌀 partita poco leggibile (favorito tra 45% e 60%)")
    w = r.get("why")
    if isinstance(w, dict) and w.get("reliability") is not None:
        lines.append(f"🔎 attendibilità {esc(w.get('family', ''))} {pct(w['reliability'])} · punteggio {w.get('score', 0):.3f}")
    if r.get("top_scores"):
        lines.append("🔢 " + " · ".join(f"{esc(s)} {pct(q)}" for s, q in r["top_scores"]))
    if stake(r):
        lines.append(stake(r))
    if all(isinstance(r.get(k), (int, float)) for k in ("p1", "px", "p2")):
        xg = f" · xG {r['xg_home']:.1f}–{r['xg_away']:.1f}" if isinstance(r.get("xg_home"), (int, float)) \
            and isinstance(r.get("xg_away"), (int, float)) else ""
        lines.append(f"📊 1 {pct(r['p1'])} · X {pct(r['px'])} · 2 {pct(r['p2'])}{xg}")
    if r.get("patterns"):
        lines.append(f"🧠 {esc(r['patterns'])}")
    if r.get("alternatives"):
        lines.append(f"↪️ <i>{esc(r['alternatives'])}</i>")
    a = r.get("analysis") or {}
    absent = [str(n).split(":")[0] for n in a.get("news") or [] if not str(n).startswith("Modulo ")]
    if absent:
        names = absent[:4]
        more = f" +{len(absent) - 4}" if len(absent) > 4 else ""
        lines.append(f"🩹 Assenti: {esc(', '.join(names))}{more}")
    if a.get("lineups") == 2:
        lines.append("📋 Formazioni ufficiali considerate")
    if r.get("market_disagree"):
        lines.append(f"⚠️ Il mercato non è d'accordo (mercato {pct(r.get('market_p'))})")
    return "\n".join(lines)


def grouped(rows, render, gap="\n\n"):
    """Rows by competition, each competition under its own heading; blocks split by blank lines."""
    blocks, last = [], object()
    for r in rows:
        if r.get("competition") != last:
            last = r.get("competition")
            blocks.append([f"🏆 <b>{esc(last).upper()}</b>"])
        blocks[-1].append(render(r))
    return "\n\n".join(b[0] + "\n" + gap.join(b[1:]) for b in blocks)


def sendable(x):
    """A pick worth a message: strong and not under the no-bet threshold."""
    return bool(x and x.get("pick") and not x.get("no_bet") and x.get("strong"))


def night_day(old, new):
    """The Rome day whose results the 23:55 run just collected, or None if this update is not it."""
    phase = ((new.get("health") or {}).get("cycle") or {}).get("phase") or ""
    at = new.get("engine_generated_at")
    if "night" not in phase or not at or at == old.get("engine_generated_at"):
        return None
    from datetime import datetime
    from zoneinfo import ZoneInfo
    local = datetime.fromisoformat(at).astimezone(ZoneInfo("Europe/Rome"))
    return (local.date() - timedelta(days=1) if local.hour < 8 else local.date()).isoformat()


def weekly_check(new, day, days=28, min_n=10, alarm=0.05):
    """Per market family over the last four weeks of live picks: stated vs landed, flagged when
    the family lands 5+ points away from what the engine says."""
    start = (date.fromisoformat(day) - timedelta(days=days - 1)).isoformat()
    fam = {}
    for r in live_rows(new).values():
        if r.get("hit") is not None and r.get("pick_p") is not None and start <= r["date"] <= day:
            fam.setdefault(r.get("pick_family") or "?", []).append(r)
    out = ["", f"🩺 <b>Controllo settimanale</b> (ultimi {days} giorni)"]
    for name, L in sorted(fam.items(), key=lambda kv: -len(kv[1])):
        if len(L) < min_n:
            continue
        hit, said = sum(r["hit"] for r in L) / len(L), sum(r["pick_p"] for r in L) / len(L)
        flag = "⚠️" if abs(hit - said) >= alarm else "✅"
        out.append(f"{flag} {esc(name)}: preso {pct(hit)} per {pct(said)} dichiarato ({len(L)} pick, "
                   f"{(hit - said) * 100:+.0f} pt)")
    return out if len(out) > 2 else []


def autocal_lines(new, day):
    """What the weekly live recalibration of this Sunday changed (owner 2026-12-21)."""
    hist = ((new.get("autocal") or {}).get("history") or [])
    entry = hist[-1] if hist else {}
    if entry.get("day") != day:
        return []
    out = ["", f"🔧 <b>Ricalibrazione automatica</b> ({entry.get('n', 0)} pick verificati)"]
    out += [f"• {esc(c)}" for c in entry.get("changes") or []] or ["• nessuna modifica"]
    if not entry.get("kept"):
        out.append(f"• correzioni invariate: {esc(entry.get('reason') or '')}")
    return out


def report(new, day):
    """End-of-day report: only the counts (taken / settled), no per-match list (owner 2026-12-20)."""
    rows = sorted([r for r in live_rows(new).values() if r["date"] == day and r.get("pick")],
                  key=lambda r: (r.get("competition") or "", r["time"], r["home"]))
    if not rows:
        return None
    done = [r for r in rows if r.get("hit") is not None]
    hits = sum(r["hit"] for r in done)
    lines = [f"🌙 <b>RESOCONTO</b> · {day_label(day)}",
             f"{len(rows)} partite · presi {hits}/{len(done)}" + (f" ({pct(hits / len(done))})" if done else "")]
    for name, keep in (("⭐ forti", sendable), ("✅ sopra soglia", lambda r: not r.get("no_bet"))):
        sub = [r for r in done if keep(r)]
        if sub:
            lines.append(f"{name}: {sum(r['hit'] for r in sub)}/{len(sub)}")
    waiting = len(rows) - len(done)
    if waiting:
        lines.append(f"⏳ {waiting} in attesa di risultato o statistiche (angoli, tiri: 2–5 giorni)")
    week = [r for r in live_rows(new).values() if r.get("hit") is not None and r.get("pick")
            and (date.fromisoformat(day) - timedelta(days=6)).isoformat() <= r["date"] <= day]
    strong_week = [r for r in week if sendable(r)]
    if week:
        lines.append(f"📅 ultimi 7 giorni: {sum(r['hit'] for r in week)}/{len(week)}"
                     + (f" · ⭐ {sum(r['hit'] for r in strong_week)}/{len(strong_week)}" if strong_week else ""))
    g = next((x for x in ((new.get("giocata") or {}).get("days") or []) if x.get("day") == day), None)
    if g and g.get("legs"):  # Bet of the day and virtual bankroll (owner 2026-12-21).
        res = {"won": f"vinta {g['profit']:+.2f} u", "lost": f"persa {g['profit']:+.2f} u"}.get(g.get("status"), "in attesa")
        lines.append(f"🎯 giocata del giorno ({esc(g.get('kind'))}, quota {g['odds']:.2f}, {g['stake']:g} u): {res}"
                     f" · capitale {g['bankroll']:.2f} u")
        for leg in g["legs"]:  # Its likeliest combo alternative, tracked next to it (owner 2026-12-22).
            alt = leg.get("alt") or {}
            if alt.get("hit") is not None:
                lines.append(f"🧩 alternativa {esc(alt.get('label'))} ({alt['p'] * 100:.0f}%): "
                             + ("presa ✅" if alt["hit"] else "non presa ❌"))
    if date.fromisoformat(day).weekday() == 6:  # Sunday: weekly calibration check (owner 2026-12-20).
        lines += weekly_check(new, day)
        lines += autocal_lines(new, day)
    return "\n".join(lines)


def messages(old, new, today=None):
    """Texts to send (Telegram HTML): at most one per kind, oldest information first."""
    today = today or date.fromisoformat(new.get("today") or date.today().isoformat())
    since = (today - timedelta(days=1)).isoformat()
    before, after = live_rows(old), live_rows(new)
    fresh, changed = [], []
    order = lambda kv: (kv[1]["date"], kv[1].get("competition") or "", kv[1]["time"], kv[1]["home"])
    for rid, r in sorted(after.items(), key=order):
        if r["date"] < since:
            continue
        o = before.get(rid)
        # Only strong picks are sent (owner 2026-12-20); a sent pick that stops being one is withdrawn.
        bet = sendable
        if r.get("hit") is None and bet(r) and not bet(o):
            fresh.append(r)
        elif bet(o) and r.get("pick") and (r["pick"] != o["pick"] or not bet(r)):
            changed.append((o, r))
    out = []
    if fresh:
        strong = sum(1 for r in fresh if r.get("strong"))
        days = sorted({r["date"] for r in fresh})
        lines = [f"⭐ <b>PRONOSTICI FORTI</b> · {', '.join(day_label(d) for d in days)}",
                 f"{len(fresh)} partite", LINE]
        out.append("\n".join(lines) + "\n\n" + grouped(fresh, card) +
                   "\n\n<i>⭐ segnale forte · base = frequenza storica dell'esito</i>")
    if changed:
        lines = [f"🔄 <b>REVISIONE PRE-PARTITA</b> · {len(changed)} giocate cambiate", LINE]
        def moved(pair):
            o, r = pair
            new = card(r, head=False) if sendable(r) else (
                f"⛔ ritirato: ora {esc(r['pick'])} {pct(shown(r))}, non più forte")
            return (f"🕘 <b>{esc(r['time'])}  {esc(r['home'])} – {esc(r['away'])}</b>\n"
                    f"❌ <s>{esc(o['pick'])} {pct(shown(o))}</s>\n" + new)
        before_pick = {id(r): o for o, r in changed}
        out.append("\n".join(lines) + "\n\n" +
                   grouped([r for _, r in changed], lambda r: moved((before_pick[id(r)], r))))
    day = night_day(old, new)
    text = report(new, day) if day else None
    if text:
        out.append(text)
    return out


def chunks(text):
    while len(text) > LIMIT:
        cut = text.rfind("\n\n", 0, LIMIT)  # Whole match blocks: no tag is cut in two.
        cut = cut if cut > LIMIT // 2 else text.rfind("\n", 0, LIMIT)
        cut = cut if cut > 0 else LIMIT
        yield text[:cut]
        text = text[cut:].lstrip("\n")
    if text:
        yield text


def send(token, chat, text, post=None):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"}).encode()
    if post is not None:
        return post(url, body)
    with urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=20) as r:
        r.read(10000)


def main(argv=None, post=None):
    argv = sys.argv[1:] if argv is None else argv
    token, chat = os.environ.get("FF_TELEGRAM_TOKEN"), os.environ.get("FF_TELEGRAM_CHAT")
    if not token or not chat:
        print("Notifications not configured.")
        return 0
    if argv[:1] == ["--test"]:
        try:
            send(token, chat, "✅ FootballFirst: notifiche attive. Riceverai i pronostici forti ⭐, le loro revisioni e "
                              "il resoconto di fine giornata.", post)
            print("Test notification sent.")
        except urllib.error.HTTPError as exc:  # 401: token wrong; 400: chat id wrong or bot never started.
            print(f"Test notification failed: HTTP {exc.code}.")
            return 1
        except OSError:
            print("Test notification failed: Telegram not reachable.")
            return 1
        return 0
    try:
        old = json.loads(open(argv[0], encoding="utf-8").read())
        new = json.loads(open(argv[1], encoding="utf-8").read())
    except (OSError, ValueError, IndexError):
        print("No previous page: nothing sent.")
        return 0
    sent = 0
    for text in messages(old, new):
        for part in chunks(text):
            try:
                send(token, chat, part, post)
                sent += 1
            except OSError:
                print("Notification failed.")
                return 0
    print(f"{sent} notification(s) sent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
