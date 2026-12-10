"""Telegram notifications of the dashboard: new forecasts, changed picks, settled picks.

Usage: python3 ff_notify.py <published data.json> <new data.json>
Compares the page that is live with the one about to be published, so it needs no state of
its own. Secrets FF_TELEGRAM_TOKEN and FF_TELEGRAM_CHAT (environment footballfirst-shadow);
without them, or without a previous page, it sends nothing. Never prints message contents.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

LIMIT = 3800  # Telegram allows 4096 characters per message.


def pct(p):
    return f"{p * 100:.0f}%" if isinstance(p, (int, float)) else "–"


def live_rows(data):
    return {r["id"]: r for r in data.get("rows", []) if r.get("origin") == "live"}


def messages(old, new, today=None):
    """Texts to send: at most one per kind, oldest information first."""
    today = today or date.fromisoformat(new.get("today") or date.today().isoformat())
    since = (today - timedelta(days=1)).isoformat()
    before, after = live_rows(old), live_rows(new)
    fresh, changed, settled = [], [], []
    for rid, r in sorted(after.items(), key=lambda kv: (kv[1]["date"], kv[1]["time"], kv[1]["home"])):
        if r["date"] < since:
            continue
        o = before.get(rid)
        if r.get("pick") and (o is None or not o.get("pick")):
            fresh.append(r)
        elif o and r.get("pick") and o.get("pick") and r["pick"] != o["pick"]:
            changed.append((o, r))
        if r.get("hit") is not None and (o is None or o.get("hit") is None):
            settled.append(r)
    out = []
    match = lambda r: f"{r['time']} {r['home']} – {r['away']}"
    if fresh:
        lines = [f"⚽ Nuovi pronostici ({len(fresh)})"]
        for r in fresh:
            play = f" · GIOCATA a {r['odds']:.2f}" if r.get("verdict") == "play" and r.get("odds") else ""
            mind = f" · quota min. {r['min_odds']:.2f}" if r.get("min_odds") and not play else ""
            lines.append(f"{match(r)} ({r['competition']}): {r['pick']} {pct(r.get('pick_p'))}{play}{mind}")
        out.append("\n".join(lines))
    if changed:
        lines = [f"🔄 Giocate cambiate alla revisione ({len(changed)})"]
        for o, r in changed:
            lines.append(f"{match(r)}: {o['pick']} {pct(o.get('pick_p'))} → {r['pick']} {pct(r.get('pick_p'))}")
        out.append("\n".join(lines))
    if settled:
        hits = sum(r["hit"] for r in settled)
        lines = [f"📋 Esiti ({hits}/{len(settled)} presi)"]
        for r in settled:
            lines.append(f"{'✅' if r['hit'] else '❌'} {r['home']} {r.get('score_ft') or ''} {r['away']}: {r['pick']}")
        out.append("\n".join(lines))
    return out


def chunks(text):
    while len(text) > LIMIT:
        cut = text.rfind("\n", 0, LIMIT)
        cut = cut if cut > 0 else LIMIT
        yield text[:cut]
        text = text[cut:].lstrip("\n")
    if text:
        yield text


def send(token, chat, text, post=None):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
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
            send(token, chat, "✅ FootballFirst: notifiche attive. Riceverai nuovi pronostici, "
                              "giocate cambiate alla revisione ed esiti.", post)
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
