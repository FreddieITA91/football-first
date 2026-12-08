"""Scenario 4: operational faults (locks, clocks, HTTP errors, disk state)."""
from datetime import datetime, timedelta, timezone
import fcntl
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import ff_daily
import ff_daily_autonomous as auto
import ff_github_shadow as host
from fault_tests.base import Base, build, dt, T
import test_ff_daily


class Auto(unittest.TestCase):
    """Autonomous harness built from the documented autonomous.json / policy contract."""

    def setUp(self):
        env = patch.dict("os.environ", {"GITHUB_ACTIONS": "false", "FF_FEED_TEST": "tok"})
        env.start()
        self.addCleanup(env.stop)
        h = tempfile.TemporaryDirectory()
        self.addCleanup(h.cleanup)
        self.root = Path(h.name)
        self.match, self.data = test_ff_daily.Daily().inputs()
        self.roles = {"fixtures": "fixture", "alpha": "result", "beta": "result", "stats": "tactical",
                      "book": "market", "club": "news"}
        self.config = {"mode": "private_autonomous_shadow", "target_competitions": ["BL1"],
                       "feeds": [{"provider": p, "url": f"https://{p}.example/feed"} for p in self.roles]}
        self.policy = {"mode": "shadow_only", "sources": [
            {"provider": p, "origin_group": p, "approved_at": dt(T - timedelta(days=60)), "archive_raw": True,
             "uses": [r], "review_ref": "synthetic"} for p, r in self.roles.items()]}
        self.save()
        self.at = T
        self.calls = []
        self.errors = {}
        self.responses()

    def save(self):
        auto.json_write(self.root, "autonomous.json", self.config)
        auto.json_write(self.root, "source-policy.json", self.policy)

    def responses(self, data=None):
        data = data or self.data
        self.docs = {p: {"generated_at": dt(self.at), **{k: [v for v in rows if v["provider"] == p]
                                                        for k, rows in data.items() if isinstance(rows, list)}}
                     for p in self.roles}

    def fetch(self, url, token):
        p = url.split("/")[2].split(".")[0]
        self.calls.append(p)
        if p in self.errors:
            raise self.errors[p]
        return json.dumps(self.docs[p]).encode()

    def run_job(self, clock=None):
        return auto.run(self.root, clock=clock or (lambda: self.at), request=self.fetch)


class AutonomousOps(Auto):
    def test_baseline_cycle(self):
        h = self.run_job()
        self.assertEqual(h["predictions_added"], 1)

    def test_two_cycles_same_instant_second_refused_without_writes(self):
        fd = os.open(self.root / ".autonomous.lock", os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with self.assertRaises(OSError):
            self.run_job()
        self.assertEqual(self.calls, [])
        self.assertFalse((self.root / "snapshot.json").exists())

    def test_engine_lock_held_refuses(self):
        f, rows = build(T, T + timedelta(hours=2))
        auto.json_write(self.root, "snapshot.json", rows)
        fd = os.open(self.root / ".shadow.lock", os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with self.assertRaises(OSError):
            ff_daily.run(self.root, T)
        self.assertFalse((self.root / "daily.json").exists())

    def test_rerun_same_instant_is_idempotent(self):
        self.run_job()
        h = self.run_job()
        self.assertEqual(h["predictions_added"], 0)
        db = sqlite3.connect(self.root / "shadow.sqlite3")
        self.assertEqual(db.execute("SELECT count(*) FROM forecasts").fetchone()[0], 1)
        db.close()

    def test_clock_backwards_mid_cycle_raises_before_snapshot(self):
        ticks = iter([T] + [T - timedelta(minutes=1)] * 50)
        with self.assertRaises(ValueError):
            self.run_job(clock=lambda: next(ticks))
        self.assertFalse((self.root / "snapshot.json").exists())
        self.assertFalse((self.root / "daily.json").exists())

    def test_clock_backwards_between_cycles_keeps_report(self):
        self.run_job()
        before = (self.root / "daily.json").read_text()
        self.at = T - timedelta(minutes=20)
        self.responses()
        with self.assertRaises(ValueError):
            self.run_job()
        self.assertEqual((self.root / "daily.json").read_text(), before)

    def http(self, code, headers):
        return HTTPError("https://x.example/feed", code, "err", headers, io.BytesIO())

    def test_http_errors_mid_cycle_back_off_and_cycle_completes(self):
        cases = ((429, {"Retry-After": "1800"}, timedelta(minutes=30)), (429, {}, timedelta(minutes=15)),
                 (403, {}, timedelta(minutes=15)), (500, {"Retry-After": "Wed, 03 Dec 2026 12:00:00 GMT"}, timedelta(hours=2)))
        for code, headers, wait in cases:
            with self.subTest(code=code, headers=headers):
                for n in ("feed-backoff.json", "shadow.sqlite3", "daily.json"):
                    (self.root / n).unlink(missing_ok=True)
                self.at = T
                self.responses()
                self.calls = []
                self.errors = {"stats": self.http(code, headers)}
                h = self.run_job()
                self.assertEqual(h["feeds"]["stats"]["status"], "http_error")
                self.assertEqual(h["predictions_added"], 1)  # other feeds still used
                until = datetime.fromisoformat(json.loads((self.root / "feed-backoff.json").read_text())["stats"])
                self.assertEqual(until, T + wait)
                self.errors = {}
                self.calls = []
                self.at = T + wait - timedelta(minutes=1)
                self.responses()
                self.assertEqual(self.run_job()["feeds"]["stats"]["status"], "backoff")
                self.assertNotIn("stats", self.calls)

    def test_retry_after_absurdly_large_is_bounded(self):
        self.errors = {"stats": self.http(429, {"Retry-After": "999999999"})}
        self.run_job()
        until = datetime.fromisoformat(json.loads((self.root / "feed-backoff.json").read_text())["stats"])
        self.assertLessEqual(until - T, timedelta(days=7), f"feed silenced until {until}")

    def test_non_http_feed_failure_isolated(self):
        self.errors = {"alpha": OSError("connection reset")}
        h = self.run_job()
        self.assertEqual(h["feeds"]["alpha"]["status"], "invalid_or_unavailable")
        self.assertEqual(h["state"], "degraded")

    def test_corrupt_feed_backoff_raises_before_network(self):
        p = self.root / "feed-backoff.json"
        p.write_text('{"stats": "2026-12-')
        p.chmod(0o600)
        with self.assertRaises(ValueError):
            self.run_job()
        self.assertEqual(self.calls, [])

    def test_symlinked_state_files_refused(self):
        outside = Path(tempfile.mkdtemp())
        target = outside / "victim.json"
        target.write_text("{}")
        target.chmod(0o600)
        for name in ("feed-backoff.json", "snapshot.json", "shadow.sqlite3"):
            with self.subTest(name=name):
                for n in ("feed-backoff.json", "snapshot.json", "shadow.sqlite3"):
                    (self.root / n).unlink(missing_ok=True)
                (self.root / name).symlink_to(target)
                self.calls = []
                try:
                    self.run_job()
                except (ValueError, OSError):
                    pass
                self.assertEqual(target.read_text(), "{}", f"{name} symlink followed for writing")

    def test_corrupt_database_detected_before_network(self):
        (self.root / "shadow.sqlite3").write_bytes(b"SQLite format 3\x00" + b"\xff" * 300)
        (self.root / "shadow.sqlite3").chmod(0o600)
        with self.assertRaises(Exception):
            self.run_job()
        self.assertEqual(self.calls, [], "feeds polled (and quota spent) before a corrupt DB aborted the cycle")


class EngineDisk(Base):
    def test_truncated_snapshot_raises_and_keeps_previous_report(self):
        f, rows = build(T, T + timedelta(hours=2))
        self.run_engine(T, rows)
        before = (self.root / "daily.json").read_text()
        p = self.root / "snapshot.json"
        p.write_text(json.dumps(rows)[:500])
        with self.assertRaises(ValueError):
            ff_daily.run(self.root, T + timedelta(minutes=15))
        self.assertEqual((self.root / "daily.json").read_text(), before)

    def test_corrupt_database_does_not_overwrite_report(self):
        f, rows = build(T, T + timedelta(hours=2))
        self.run_engine(T, rows)
        before = (self.root / "daily.json").read_text()
        (self.root / "shadow.sqlite3").write_bytes(b"garbage" * 100)
        with self.assertRaises(Exception):
            ff_daily.run(self.root, T + timedelta(minutes=15))
        self.assertEqual((self.root / "daily.json").read_text(), before)

    def test_daily_report_symlink_not_followed(self):
        outside = Path(tempfile.mkdtemp()) / "victim"
        outside.write_text("keep")
        (self.root / "daily.json").symlink_to(outside)
        f, rows = build(T, T + timedelta(hours=2))
        self.run_engine(T, rows)
        self.assertEqual(outside.read_text(), "keep")
        self.assertFalse((self.root / "daily.json").is_symlink())

    def test_world_readable_policy_refused(self):
        f, rows = build(T, T + timedelta(hours=2))
        self.write("snapshot.json", rows)
        (self.root / "source-policy.json").chmod(0o644)
        with self.assertRaises(ValueError):
            ff_daily.run(self.root, T)


class Checkpoint(unittest.TestCase):
    def setUp(self):
        h = tempfile.TemporaryDirectory()
        self.addCleanup(h.cleanup)
        base = Path(h.name)
        self.repo, self.work = base / "repo", base / "work"
        (self.repo / "config").mkdir(parents=True)
        self.work.mkdir(mode=0o700)
        auto.json_write(self.repo / "config", "source-policy.json", {"mode": "shadow_only", "github_private_archive": True,
            "sources": [{"provider": "cal", "origin_group": "cal", "uses": ["fixture"], "archive_raw": True,
                         "github_private_archive": True, "approved_at": "2020-01-01T00:00:00Z", "review_ref": "s"}]})
        auto.json_write(self.repo / "config", "autonomous.json", {"mode": "private_autonomous_shadow",
                                                                  "feeds": [{"provider": "cal", "url": "https://c.example/f"}]})
        cp = self.repo / "checkpoint"
        cp.mkdir()
        for n in host.REQUIRED:
            (cp / n).write_text("x")
        self.executed = []

    def go(self):
        return host.checkpoint(self.repo, self.work, self.executed.append, lambda: None, mode="cycle")

    def test_symlinked_checkpoint_file_refused_before_engine(self):
        outside = self.repo.parent / "secret"
        outside.write_text("s")
        (self.repo / "checkpoint" / "daily.json").unlink()
        (self.repo / "checkpoint" / "daily.json").symlink_to(outside)
        with self.assertRaises(ValueError):
            self.go()
        self.assertEqual(self.executed, [])

    def test_missing_required_checkpoint_refused(self):
        (self.repo / "checkpoint" / "shadow.sqlite3").unlink()
        with self.assertRaises(ValueError):
            self.go()
        self.assertEqual(self.executed, [])

    def test_evidence_checksum_mismatch_refused(self):
        d = self.repo / "checkpoint" / "raw-normalized"
        d.mkdir()
        (d / ("a" * 64 + ".json")).write_text("not matching")
        with self.assertRaises(ValueError):
            self.go()
        self.assertEqual(self.executed, [])
