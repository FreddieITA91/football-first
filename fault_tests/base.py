"""Shared builders for the black-box fault campaign (synthetic data only)."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from test_ff_daily import T, dt, evidence, fixture, result

ROME = ZoneInfo("Europe/Rome")
APPROVED = datetime(2026, 1, 1, tzinfo=timezone.utc)
ROLES = {"fixtures": ["fixture"], "alpha": ["result"], "beta": ["result"],
         "book": ["market"], "book2": ["market"], "stats": ["tactical"], "club": ["news"]}


def rome_day(t):
    return t.astimezone(ROME).date().isoformat()


def build(t0, kickoff, key="future", home="h", away="a", comp="BL1", books=("a", "b"),
          quote_hours=(1, 3), history=3, provider_book="book"):
    """A scheduled fixture with `history` venue matches per side and two-origin results."""
    f = {**fixture(key, kickoff, home, away), "competition": comp}
    past = []
    for i in range(history):
        for side in ("h", "a"):
            row = {**fixture(f"{key}-{side}{i}", t0 - timedelta(days=i + 1, hours=1 if side == "a" else 0),
                             home if side == "h" else f"x{i}", away if side == "a" else f"y{i}"),
                   "competition": comp}
            for p in ("alpha", "beta"):
                past.append(result(row, p, t0 - timedelta(minutes=2), [2, 1] if side == "h" else [1, 1]))
    quotes = [{**evidence(provider_book, f"{key}-{b}-{h}", t0 - timedelta(hours=h)), **f,
               "bookmaker": b, "market": "1X2_FT", "decimal": [2 + h / 10, 3.4, 3.6]}
              for h in quote_hours for b in books]
    cov = [{**evidence("fixtures", "coverage", t0), "competition": comp, "day": rome_day(t0), "status": "COMPLETE"}]
    rows = {"generated_at": dt(t0), "fixture": [{**f, **evidence("fixtures", key, t0), "status": "SCHEDULED"}],
            "result": past, "market": quotes, "coverage": cov}
    return f, rows


class Base(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"GITHUB_ACTIONS": "false"})
        env.start()
        self.addCleanup(env.stop)
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)
        self.policy = {"mode": "shadow_only", "sources": [
            {"provider": p, "origin_group": p, "approved_at": dt(APPROVED), "uses": roles,
             "archive_raw": True, "review_ref": f"synthetic-{p}"} for p, roles in ROLES.items()]}
        self.save_policy()

    def save_policy(self):
        self.write("source-policy.json", self.policy)

    def write(self, name, value):
        p = self.root / name
        p.write_text(json.dumps(value))
        p.chmod(0o600)

    def run_engine(self, now, rows=None, **kw):
        import ff_daily
        if rows is not None:
            self.write("snapshot.json", rows)
        return ff_daily.run(self.root, now, **kw)

    def assert_no_model_forecast(self, r):
        # Without verified history only a market-only forecast may be issued.
        for p in r["predictions_today"]:
            self.assertEqual(set(p["profiles"]), {"market_only"})
            self.assertEqual(p["applied"], "market_only")

    def db_rows(self, sql, args=()):
        db = sqlite3.connect(self.root / "shadow.sqlite3")
        try:
            return db.execute(sql, args).fetchall()
        finally:
            db.close()


def check_probs(case, profiles):
    for name, p in profiles.items():
        trio = [p["home"], p["draw"], p["away"]]
        for v in trio + [p["total_ge_3"], p["both_score"]]:
            case.assertTrue(isinstance(v, float) and v == v and abs(v) != float("inf"), (name, v))
            case.assertGreaterEqual(v, 0.0, name)
            case.assertLessEqual(v, 1.0, name)
        case.assertAlmostEqual(sum(trio), 1.0, places=9, msg=name)
