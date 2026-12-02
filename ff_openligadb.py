"""Private, opt-in OpenLigaDB candidate cache. Never approves evidence."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import random
import re
import stat
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://api.openligadb.de"
MAX_BYTES = 4_000_000
INTERVAL = 6 * 3600


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@contextmanager
def lock_cache(path, checkout):
    p = Path(path)
    if not p.is_absolute() or p.is_symlink() or p.resolve() != p:
        raise ValueError("Provide a canonical, absolute private cache directory")
    for repo in (Path(checkout).resolve(), Path(__file__).resolve().parent):
        if p == repo or repo in p.parents or p in repo.parents:
            raise ValueError("Cache must be outside the checkout")
    s = p.stat()
    if not stat.S_ISDIR(s.st_mode) or s.st_mode & 0o077 or s.st_uid != os.getuid():
        raise ValueError("Cache directory must be owner-only")
    fd = os.open(p / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb") as lock:
        s = os.fstat(lock.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077 or s.st_uid != os.getuid():
            raise ValueError("Invalid cache lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield p


def fetch(url, contact):
    with build_opener(NoRedirect()).open(Request(url, headers={
        "User-Agent": f"FootballFirstResearch/1.0 ({contact})",
        "Accept": "application/json",
    }), timeout=15) as response:
        payload = response.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise ValueError("Oversized response")
    return json.loads(payload)


def update(cache, year, matchday, contact, *, clock=time.time, jitter=random.uniform,
           request=fetch, sleep=time.sleep):
    """Call under the cache lock. At most one poll and one conditional fetch."""
    if (type(year) is not int or not 2000 <= year <= 2200
            or type(matchday) is not int or not 1 <= matchday <= 34):
        raise ValueError("Unsupported Bundesliga season or matchday")
    if not re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", contact):
        raise ValueError("Configure a contactable email address")
    path = cache / "bl1.json"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        state = {}
    else:
        with os.fdopen(fd, "rb") as source:
            s = os.fstat(source.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077 or s.st_uid != os.getuid():
                raise ValueError("Invalid cache file")
            raw = source.read(8 * MAX_BYTES + 1)
            if len(raw) > 8 * MAX_BYTES:
                raise ValueError("Oversized cache")
            state = json.loads(raw)
        if not isinstance(state, dict):
            raise ValueError("Invalid cache schema")
    now = clock()
    entries = state.get("entries", {}) if state.get("year") == year else {}
    entry = entries.get(str(matchday), {})
    rows = entry.get("rows", [])
    observed = entry.get("observed_at")
    if now < state.get("next_poll", 0):
        return rows, observed, "cached" if observed is not None else "waiting"
    # Persist the throttle before network I/O, including interrupted requests.
    state.update(year=year, entries=entries, next_poll=now + INTERVAL + jitter(15, 120))

    def save():
        fd, temp = tempfile.mkstemp(dir=cache)
        try:
            with os.fdopen(fd, "w") as out:
                json.dump(state, out, ensure_ascii=False, allow_nan=False)
            os.replace(temp, path)
        finally:
            Path(temp).unlink(missing_ok=True)

    save()
    try:
        sleep(jitter(1, 5))
        target = f"bl1/{year}/{matchday}"
        marker_before = request(f"{BASE}/getlastchangedate/{target}", contact)
        if not isinstance(marker_before, str) or not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?", marker_before):
            raise ValueError("Invalid change marker")
        status = "unchanged"
        if marker_before != entry.get("marker") or observed is None:
            rows = request(f"{BASE}/getmatchdata/{target}", contact)
            if (not isinstance(rows, list) or len(rows) > 9
                    or not all(isinstance(row, dict) and isinstance(row.get("group"), dict)
                               and row["group"].get("groupOrderID") == matchday for row in rows)):
                raise ValueError("Invalid season payload")
            observed = clock()
            entries[str(matchday)] = dict(rows=rows, observed_at=observed, marker=marker_before)
            status = "fetched"
        state["failures"] = 0
    except (OSError, ValueError) as exc:
        # Keep the last actual retrieval time; cached scores aren't fresh evidence.
        rows = entry.get("rows", [])
        observed = entry.get("observed_at")
        failures = min(state.get("failures", 0) + 1, 8)
        state["failures"] = failures
        backoff = min(INTERVAL * 2 ** (failures - 1), 7 * 86400)
        if isinstance(exc, HTTPError) and (exc.code == 429 or 500 <= exc.code <= 599):
            retry = (exc.headers or {}).get("Retry-After", "")
            if re.fullmatch(r"[0-9]{1,10}", retry):
                backoff = max(backoff, int(retry))
        state["next_poll"] = max(state["next_poll"], now + backoff + jitter(15, 120))
        status = "unavailable_cached" if observed is not None else "unavailable"
    save()
    return rows, observed, status
