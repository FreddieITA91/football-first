"""Which work a scheduled private cycle does, by Rome local time.

GitHub starts the workflow every ten minutes; most starts find nothing to do and
exit before any request. Three kinds of work exist:

- morning: from 08:00 Rome, once a day. Collects calendar, odds, results and
  news, and issues the forecasts for every fixture of the Rome day.
- prematch: when an issued forecast kicks off within PREMATCH_LEAD. Collects
  lineups, absences and fresh odds and revises that forecast once.
- night: from 23:55 Rome, once a day (or after midnight if that start was
  missed). Collects results and post-match statistics; issues nothing.
"""
from datetime import time, timedelta
import json
import sqlite3
from zoneinfo import ZoneInfo

from ff_daily import PREMATCH_LEAD, j, read, stamp
from ff_daily_fd import write

ROME = ZoneInfo("Europe/Rome")
MORNING = time(8, 0)
NIGHT = time(23, 55)
STATE = "schedule.json"


def load(folder):
    path = folder / STATE
    if not (path.exists() or path.is_symlink()):
        return {}
    try:
        state = read(path, 10000)
        return {k: state[k] for k in ("morning", "night") if isinstance(state.get(k), str)}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}  # Lost bookkeeping repeats one morning or night run at worst.


def due_prematch(folder, now):
    """Issued, not yet revised forecasts kicking off within the lead window."""
    path = folder / "shadow.sqlite3"
    if not path.exists():
        return []
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1)
    try:
        rows = db.execute("SELECT id,kickoff,issued,body FROM forecasts WHERE kickoff>? AND kickoff<=?",
                          (now.isoformat(), (now + PREMATCH_LEAD).isoformat())).fetchall()
    except sqlite3.Error:
        return []
    finally:
        db.close()
    due = []
    for key, kickoff, issued, body in rows:
        k = stamp(kickoff)
        if now < k <= now + PREMATCH_LEAD and k - stamp(issued) > PREMATCH_LEAD and "early" not in json.loads(body):
            due.append(key)
    return sorted(due)


def phase(folder, now):
    """Return (label, plan) or (None, None) when nothing is due."""
    local = now.astimezone(ROME)
    today = local.date()
    state = load(folder)
    if local.time() >= NIGHT and state.get("night") != today.isoformat():
        return "night", {"issue": False, "revise": False, "night_day": today.isoformat(), "prematch": []}
    yesterday = (today - timedelta(days=1)).isoformat()
    # A missed 23:55 start is caught up after midnight. The first night after the first
    # morning counts too (no night recorded yet); only a store that never ran waits.
    if (local.time() < MORNING and state.get("night") != yesterday
            and (state.get("night") or state.get("morning")) is not None):
        return "night", {"issue": False, "revise": False,
                         "night_day": yesterday, "prematch": []}
    morning = local.time() >= MORNING and state.get("morning") != today.isoformat()
    prematch = due_prematch(folder, now)
    if morning and prematch:
        label = "morning+prematch"
    elif morning:
        label = "morning"
    elif prematch:
        label = "prematch"
    else:
        return None, None
    return label, {"issue": local.time() >= MORNING, "revise": bool(prematch), "prematch": prematch,
                   "morning_day": today.isoformat() if morning else None}


def done(folder, plan):
    state = load(folder)
    if plan.get("morning_day"):
        state["morning"] = plan["morning_day"]
    if plan.get("night_day"):
        state["night"] = plan["night_day"]
    write(folder, STATE, (j(state) + "\n").encode())


def manual(now):
    """A manual cycle collects everything and issues today's forecasts, revising nothing."""
    local = now.astimezone(ROME)
    return "manual", {"issue": local.time() >= MORNING, "revise": False, "prematch": []}
