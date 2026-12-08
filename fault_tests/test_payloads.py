"""Scenario 1 (+ feed-level parts of 2/4/5): malformed payloads from each feed."""
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

import ff_daily_fdcouk as fdcouk
import ff_daily_fd as fd
from fault_tests.base import Base, dt, fixture, T

LONDON = ZoneInfo("Europe/London")
K = T + timedelta(hours=6)
FX = {**fixture("future", K, "h", "a"), "status": "SCHEDULED"}
ALIASES = {"BL1": {"Home FC": "h", "Away FC": "a", "Other": "o"}}
HEAD = ["Div", "Date", "Time", "HomeTeam", "AwayTeam", "B365H", "B365D", "B365A", "BWH", "BWD", "BWA",
        "AvgH", "AvgD", "AvgA"]


def row(kickoff=K, home="Home FC", away="Away FC", b365=("2.10", "3.60", "3.40"), bw=("2.00", "3.70", "3.50")):
    local = kickoff.astimezone(LONDON)
    return {"Div": "D1", "Date": local.strftime("%d/%m/%Y"), "Time": local.strftime("%H:%M"),
            "HomeTeam": home, "AwayTeam": away, "B365H": b365[0], "B365D": b365[1], "B365A": b365[2],
            "BWH": bw[0], "BWD": bw[1], "BWA": bw[2], "AvgH": "2.05", "AvgD": "3.65", "AvgA": "3.45"}


def csv(rows, head=HEAD, nl="\n"):
    return (nl.join([",".join(head)] + [",".join(r.get(h, "") for h in head) for r in rows]) + nl).encode()


def decode(raw, fixtures=(FX,), observed=T):
    return fdcouk.decode(raw, ["BL1"], ALIASES, list(fixtures), observed)[0]


def books(rows):
    return sorted((r["bookmaker"], tuple(r["decimal"])) for r in rows)


BASELINE = [("b365", (2.1, 3.6, 3.4)), ("bw", (2.0, 3.7, 3.5))]


class FdcoukPayloads(unittest.TestCase):
    def test_baseline(self):
        self.assertEqual(books(decode(csv([row()]))), BASELINE)

    def test_utf8_bom(self):
        self.assertEqual(books(decode(b"\xef\xbb\xbf" + csv([row()]))), BASELINE)

    def test_crlf(self):
        self.assertEqual(books(decode(csv([row()], nl="\r\n"))), BASELINE)

    def test_reordered_columns(self):
        head = list(reversed(HEAD))
        self.assertEqual(books(decode(csv([row()], head=head))), BASELINE)

    def test_missing_time_column_gives_nothing(self):
        self.assertEqual(decode(csv([row()], head=[h for h in HEAD if h != "Time"])), [])

    def test_missing_one_price_column_drops_that_book_only(self):
        self.assertEqual(books(decode(csv([row()], head=[h for h in HEAD if h != "BWD"]))), BASELINE[:1])

    def test_empty_header_only_and_html(self):
        for raw in (b"", csv([]), b"<!DOCTYPE html><html><body><h1>503 Service Unavailable</h1></body></html>",
                    b"\x00\x01garbage"):
            with self.subTest(raw=raw[:20]):
                self.assertEqual(decode(raw), [])

    def test_truncated_last_row_missing_fields(self):
        # A row shorter than the header may be a cut download: the whole row is dropped.
        full = csv([row()]).decode().rstrip("\n")
        cut = full.split("\n")[0] + "\n" + ",".join(full.split("\n")[1].split(",")[:10])
        self.assertEqual(books(decode(cut.encode())), [])

    def test_wrong_encoding_is_rejected_not_crash(self):
        raw = csv([row(), row(home="M\xe1laga", away="Other")]).decode().encode("latin-1")
        try:
            out = decode(raw)
        except ValueError:
            return
        self.assertIn(books(out), ([], BASELINE))

    def test_match_appearing_twice_is_dropped(self):
        self.assertEqual(decode(csv([row(), row(kickoff=K + timedelta(minutes=10))])), [])

    def test_observed_at_or_after_kickoff_unused(self):
        for at in (K, K + timedelta(minutes=1)):
            self.assertEqual(decode(csv([row()]), observed=at), [])

    def test_absurd_prices(self):
        for bad in (("1.0", "3", "4"), ("nan", "3", "4"), ("-2", "3", "4"), ("1500", "3", "4"),
                    ("inf", "3", "4"), ("", "", "")):
            with self.subTest(bad=bad):
                out = decode(csv([row(b365=bad)]))
                self.assertEqual(books(out), BASELINE[1:])

    def test_unquoted_decimal_comma_shifts_columns(self):
        # A locale-formatted price adds one field; every later column shifts by one.
        out = decode(csv([row(b365=("2,1", "3.6", "3.4"))]))
        self.assertEqual(out, [], f"misaligned row produced quotes: {books(out)}")

    def test_swapped_alias_does_not_match(self):
        swapped = {"BL1": {"Home FC": "a", "Away FC": "h"}}
        self.assertEqual(fdcouk.decode(csv([row()]), ["BL1"], swapped, [FX], T)[0], [])

    def test_alias_to_unrelated_team_does_not_match(self):
        wrong = {"BL1": {"Home FC": "zz", "Away FC": "a"}}
        self.assertEqual(fdcouk.decode(csv([row()]), ["BL1"], wrong, [FX], T)[0], [])

    def test_dst_london_times_after_and_before_switch(self):
        sun = datetime(2026, 10, 25, 15, 0, tzinfo=timezone.utc)   # 15:00 GMT = 16:00 CET
        sat = datetime(2026, 10, 24, 14, 0, tzinfo=timezone.utc)   # 15:00 BST = 16:00 CEST
        for ko, text in ((sun, ("25/10/2026", "15:00")), (sat, ("24/10/2026", "15:00"))):
            with self.subTest(ko=ko):
                f = {**FX, "kickoff": dt(ko)}
                r = {**row(), "Date": text[0], "Time": text[1]}
                out = fdcouk.decode(csv([r]), ["BL1"], ALIASES, [f], ko - timedelta(hours=6))[0]
                self.assertEqual(len(out), 2)
                self.assertEqual({x["kickoff"] for x in out}, {dt(ko)})
        # Rome wall clock written as if London must not match (60 min off).
        f = {**FX, "kickoff": dt(sun)}
        r = {**row(), "Date": "25/10/2026", "Time": "16:00"}
        self.assertEqual(fdcouk.decode(csv([r]), ["BL1"], ALIASES, [f], sun - timedelta(hours=6))[0], [])


class FdcoukCollect(unittest.TestCase):
    CFG = {"competitions": ["BL1"], "team_aliases": ALIASES}

    def setUp(self):
        h = tempfile.TemporaryDirectory()
        self.addCleanup(h.cleanup)
        self.root = Path(h.name)
        self.calls = []

    def fetch_with(self, result):
        def fetch(url):
            self.calls.append(url)
            if isinstance(result, Exception):
                raise result
            return result
        return fetch

    def test_429_with_and_without_retry_after_backs_off(self):
        for headers, wait in (({"Retry-After": "7200"}, timedelta(hours=2)), ({}, timedelta(minutes=15))):
            with self.subTest(headers=headers):
                (self.root / fdcouk.STATE).unlink(missing_ok=True)
                self.calls = []
                err = HTTPError(fdcouk.URL, 429, "slow", headers, io.BytesIO())
                rows, st = fdcouk.collect(self.root, self.CFG, [FX], lambda: T, self.fetch_with(err))
                self.assertEqual((rows, st["status"]), ([], "http_error"))
                state = json.loads((self.root / fdcouk.STATE).read_text())
                self.assertEqual(datetime.fromisoformat(state["backoff_until"]), T + wait)
                ok = self.fetch_with(csv([row()]))
                st = fdcouk.collect(self.root, self.CFG, [FX], lambda: T + wait - timedelta(minutes=1), ok)[1]
                self.assertEqual(st["status"], "backoff")
                self.assertEqual(len(self.calls), 1)

    def test_500_and_403_back_off(self):
        for code in (500, 403):
            with self.subTest(code=code):
                (self.root / fdcouk.STATE).unlink(missing_ok=True)
                err = HTTPError(fdcouk.URL, code, "x", {}, io.BytesIO())
                fdcouk.collect(self.root, self.CFG, [FX], lambda: T, self.fetch_with(err))
                self.assertIn("backoff_until", json.loads((self.root / fdcouk.STATE).read_text()))

    def test_clock_backwards_raises_before_fetch(self):
        fdcouk.collect(self.root, self.CFG, [FX], lambda: T, self.fetch_with(csv([row()])))
        with self.assertRaises(ValueError):
            fdcouk.collect(self.root, self.CFG, [FX], lambda: T - timedelta(hours=4), self.fetch_with(csv([row()])))
        self.assertEqual(len(self.calls), 1)

    def test_corrupt_truncated_or_symlinked_state_raises_before_fetch(self):
        outside = Path(tempfile.mkdtemp()) / "x.json"
        outside.write_text(json.dumps({}))
        outside.chmod(0o600)
        for setup in ("truncated", "symlink"):
            with self.subTest(setup=setup):
                p = self.root / fdcouk.STATE
                p.unlink(missing_ok=True)
                if setup == "truncated":
                    p.write_text('{"fetched_at": "2026-12-0')
                    p.chmod(0o600)
                else:
                    p.symlink_to(outside)
                with self.assertRaises(ValueError):
                    fdcouk.collect(self.root, self.CFG, [FX], lambda: T, self.fetch_with(csv([row()])))
                self.assertEqual(self.calls, [])

    def test_tampered_archive_rejected(self):
        raw = csv([row()])
        import hashlib
        d = hashlib.sha256(raw).hexdigest()
        (self.root / fdcouk.RAW).mkdir(mode=0o700)
        p = self.root / fdcouk.RAW / f"{d}.csv"
        p.write_bytes(b"tampered")
        p.chmod(0o600)
        with self.assertRaises(ValueError):
            fdcouk.collect(self.root, self.CFG, [FX], lambda: T, self.fetch_with(raw))

    def test_unchanged_file_is_dropped_after_four_days(self):
        # Documented design: a re-fetch confirms the published price list is still live,
        # but bytes unchanged for more than four days are an abandoned file.
        raw = csv([row()])
        first, _ = fdcouk.collect(self.root, self.CFG, [FX], lambda: T - timedelta(hours=5), self.fetch_with(raw))
        self.assertEqual(len(first), 2)
        state = json.loads((self.root / fdcouk.STATE).read_text())
        state["first_seen"] = (T - timedelta(days=4, hours=3)).isoformat()
        state["fetched_at"] = (T - timedelta(hours=9)).isoformat()
        (self.root / fdcouk.STATE).write_text(json.dumps(state))
        (self.root / fdcouk.STATE).chmod(0o600)
        second, status = fdcouk.collect(self.root, self.CFG, [FX], lambda: T - timedelta(hours=2), self.fetch_with(raw))
        self.assertEqual((second, status["status"]), ([], "stale_file"))


def entry(code, i, kickoff, status="TIMED", home=10, away=11):
    return {"id": i, "competition": {"code": code}, "season": {"startDate": "2026-08-01"},
            "utcDate": kickoff.isoformat(), "status": status, "homeTeam": {"id": home}, "awayTeam": {"id": away},
            "score": {"fullTime": {"home": None, "away": None}}}


NOW = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)


def page(code, matches, count=None):
    return json.dumps({"matches": matches, "resultSet": {"count": len(matches) if count is None else count}}).encode()


class FdPayloads(Base):
    def setUp(self):
        super().setUp()
        self.rule = {"provider": fd.PROVIDER, "uses": ["fixture"], "archive_raw": True,
                     "approved_at": dt(NOW - timedelta(days=5)), "origin_group": "fdorg",
                     "review_ref": "synthetic", "competitions": ["BL1", "PL", "SA"]}
        self.policy["sources"].append(self.rule)
        self.save_policy()

    def collect(self, responses, now=NOW):
        calls = []

        def fetch(url, token):
            code = url.split("/competitions/")[1].split("/")[0]
            calls.append(code)
            r = responses[code]
            if isinstance(r, Exception):
                raise r
            return r
        out = fd.collect(self.root, True, "tok", clock=lambda: now, fetch=fetch, sleep=lambda s: None)
        return out, calls, json.loads((self.root / "snapshot.json").read_text())

    def good(self, code, i):
        return page(code, [entry(code, i, NOW + timedelta(hours=3))])

    def coverage(self, snap):
        return {c["competition"]: c["status"] for c in snap["coverage"]}

    def test_bom_json_accepted(self):
        out, _, snap = self.collect({"BL1": b"\xef\xbb\xbf" + self.good("BL1", 1), "PL": self.good("PL", 2),
                                     "SA": self.good("SA", 3)})
        self.assertEqual(out["unavailable"], [])
        self.assertEqual(self.coverage(snap), {"BL1": "COMPLETE", "PL": "COMPLETE", "SA": "COMPLETE"})

    def test_malformed_body_for_one_competition_isolated(self):
        bad_bodies = (b"", self.good("PL", 2)[:40], b"<html><body>502 Bad Gateway</body></html>",
                      json.dumps({"matches": [{**entry("PL", 2, NOW + timedelta(hours=3)),
                                               "homeTeam": {"id": 10, "name": "M\xfcnchen"}}],
                                  "resultSet": {"count": 1}}, ensure_ascii=False).encode("latin-1"))
        for body in bad_bodies:
            with self.subTest(body=body[:30]):
                out, calls, snap = self.collect({"BL1": self.good("BL1", 1), "PL": body, "SA": self.good("SA", 3)})
                self.assertEqual(out["unavailable"], ["PL"])
                self.assertNotEqual(self.coverage(snap).get("PL"), "COMPLETE")
                self.assertEqual(sorted(r["match_id"] for r in snap["fixture"]), ["fd-1", "fd-3"])

    def test_empty_but_complete_vs_count_mismatch(self):
        out, _, snap = self.collect({"BL1": page("BL1", []), "PL": page("PL", [], count=5),
                                     "SA": json.dumps({"matches": []}).encode()})
        self.assertEqual(self.coverage(snap), {"BL1": "COMPLETE", "PL": "PARTIAL", "SA": "PARTIAL"})

    def test_duplicate_match_with_different_kickoffs_not_forecastable(self):
        body = page("BL1", [entry("BL1", 1, NOW + timedelta(hours=3)), entry("BL1", 1, NOW + timedelta(hours=5))])
        out, _, snap = self.collect({"BL1": body, "PL": self.good("PL", 2), "SA": self.good("SA", 3)})
        self.assertNotEqual(self.coverage(snap)["BL1"], "COMPLETE")
        kept = [r for r in snap["fixture"] if r["match_id"] == "fd-1"]
        self.assertEqual(kept, [], "ambiguous kickoff: first copy silently kept as schedulable")

    def test_postponed_and_cancelled_mapped(self):
        body = page("BL1", [entry("BL1", 1, NOW + timedelta(hours=3), "POSTPONED"),
                            entry("BL1", 2, NOW + timedelta(hours=3), "CANCELLED", 12, 13)])
        out, _, snap = self.collect({"BL1": body, "PL": page("PL", []), "SA": page("SA", [])})
        self.assertEqual(sorted(r["status"] for r in snap["fixture"]), ["CANCELLED", "POSTPONED"])

    def test_429_mid_cycle_backoff_with_and_without_retry_after(self):
        for headers, wait in (({"Retry-After": "3600"}, timedelta(hours=1)), ({}, timedelta(minutes=15)),
                              ({"Retry-After": "5"}, timedelta(minutes=15))):
            with self.subTest(headers=headers):
                (self.root / "fd-backoff.json").unlink(missing_ok=True)
                err = HTTPError("u", 429, "limit", headers, io.BytesIO())
                out, calls, snap = self.collect({"BL1": self.good("BL1", 1), "PL": err, "SA": self.good("SA", 3)})
                self.assertEqual(calls, ["BL1", "PL"])
                self.assertEqual(out["unavailable"], ["PL", "SA"])
                self.assertEqual([r["match_id"] for r in snap["fixture"]], ["fd-1"])
                until = datetime.fromisoformat(json.loads((self.root / "fd-backoff.json").read_text())["until"])
                self.assertEqual(until, NOW + wait)
                out, calls, _ = self.collect({"BL1": self.good("BL1", 1), "PL": self.good("PL", 2),
                                              "SA": self.good("SA", 3)}, now=NOW + wait - timedelta(seconds=1))
                self.assertEqual(calls, [])

    def test_provider_down_for_one_competition_does_not_starve_others(self):
        err = HTTPError("u", 500, "down", {}, io.BytesIO())
        seen = set()
        for step in range(4):
            (self.root / "snapshot.json").unlink(missing_ok=True)
            _, calls, _ = self.collect({"BL1": self.good("BL1", 1), "PL": err, "SA": self.good("SA", 3)},
                                       now=NOW + timedelta(minutes=16 * step))
            seen.update(calls)
        self.assertIn("SA", seen, "a 500 on PL alone blocked SA in every cycle")

    def test_corrupt_backoff_state_raises_before_fetch(self):
        p = self.root / "fd-backoff.json"
        p.write_text('{"until": ')
        p.chmod(0o600)
        with self.assertRaises(ValueError):
            self.collect({"BL1": self.good("BL1", 1), "PL": self.good("PL", 2), "SA": self.good("SA", 3)})

    def test_corrupt_result_state_does_not_discard_fetched_calendar(self):
        self.rule["uses"] = ["fixture", "result"]
        self.save_policy()
        p = self.root / fd.RESULT_STATE
        p.write_text('{"repaired": {"BL1": "2026-12-0')
        p.chmod(0o600)
        calls = []

        def fetch(url, token):
            calls.append(url)
            code = url.split("/competitions/")[1].split("/")[0]
            return self.good(code, {"BL1": 1, "PL": 2, "SA": 3}[code])
        try:
            out = fd.collect(self.root, True, "tok", clock=lambda: NOW, fetch=fetch, sleep=lambda s: None)
        except ValueError:
            self.assertEqual(calls, [], "requests spent, then the whole calendar was discarded")
            return
        self.assertEqual(out["calendar_matches"], 3)

    def test_cron_gap_repair_covers_whole_gap(self):
        self.rule["uses"] = ["fixture", "result"]
        self.rule["competitions"] = ["BL1"]
        self.save_policy()
        last = NOW - timedelta(days=5)
        p = self.root / fd.RESULT_STATE
        p.write_text(json.dumps({"repaired": {"BL1": last.isoformat()}}))
        p.chmod(0o600)
        urls = []

        def fetch(url, token):
            urls.append(url)
            return page("BL1", [])
        fd.collect(self.root, True, "tok", clock=lambda: NOW, fetch=fetch, sleep=lambda s: None)
        rep = [u for u in urls if "status=FINISHED" in u][0]
        start = rep.split("dateFrom=")[1][:10]
        self.assertLessEqual(start, last.date().isoformat())
