"""Scenario 2: timing faults through the daily engine."""
from datetime import datetime, timedelta, timezone
from fault_tests.base import Base, build, dt, evidence, T


class Timing(Base):
    def test_kickoff_moved_later_after_odds_drops_old_quotes(self):
        k1 = T + timedelta(hours=2)
        f, rows = build(T, k1)
        moved = {**rows["fixture"][0], "kickoff": dt(k1 + timedelta(hours=3))}
        rows["fixture"] = [moved]
        r = self.run_engine(T, rows)
        self.assertEqual(r["predictions_added"], 1)
        p = r["predictions_today"][0]
        self.assertIsNone(p["market"], "quotes priced for the old kickoff were used")
        self.assertNotIn("market", p["profiles"])

    def test_kickoff_moved_earlier_after_odds_drops_old_quotes(self):
        k1 = T + timedelta(hours=6)
        f, rows = build(T, k1)
        rows["fixture"] = [{**rows["fixture"][0], "kickoff": dt(T + timedelta(hours=1))}]
        p = self.run_engine(T, rows)["predictions_today"][0]
        self.assertIsNone(p["market"])

    def test_postponed_and_cancelled_never_forecast(self):
        for status in ("POSTPONED", "CANCELLED"):
            with self.subTest(status=status):
                for n in ("shadow.sqlite3", "daily.json"):
                    (self.root / n).unlink(missing_ok=True)
                f, rows = build(T, T + timedelta(hours=2))
                rows["fixture"][0]["status"] = status
                r = self.run_engine(T, rows)
                self.assertEqual(r["predictions_added"], 0)
                self.assertEqual(r["predictions_today"], [])

    def test_postponed_after_forecast_is_never_scored(self):
        k = T + timedelta(hours=2)
        f, rows = build(T, k)
        self.assertEqual(self.run_engine(T, rows)["predictions_added"], 1)
        # Replayed a week later on a new date: identity (kickoff) differs from forecast.
        later = T + timedelta(days=7, hours=4)
        new_k = k + timedelta(days=7)
        g = {**f, "kickoff": dt(new_k)}
        res = [{**r, "observed_at": dt(later)} for r in
               (__import__("test_ff_daily").result(g, "alpha", later), __import__("test_ff_daily").result(g, "beta", later))]
        r = self.run_engine(later, {"generated_at": dt(later), "result": res})
        self.assertEqual(r["scored_history"], 0)

    def test_same_match_twice_with_conflicting_kickoffs(self):
        f, rows = build(T, T + timedelta(hours=2))
        dup = {**rows["fixture"][0], "kickoff": dt(T + timedelta(hours=4)),
               **evidence("fixtures", "future-dup", T - timedelta(minutes=10))}
        rows["fixture"].append(dup)
        r = self.run_engine(T, rows)
        self.assertLessEqual(r["predictions_added"], 1)
        if r["predictions_added"]:
            self.assertEqual(r["predictions_today"][0]["kickoff"], rows["fixture"][0]["kickoff"])

    def test_same_match_twice_identical_rows_forecast_once(self):
        f, rows = build(T, T + timedelta(hours=2))
        rows["fixture"].append({**rows["fixture"][0], **evidence("fixtures", "again", T - timedelta(minutes=5))})
        r = self.run_engine(T, rows)
        self.assertEqual(r["predictions_added"], 1)
        self.assertEqual(len(self.db_rows("SELECT id FROM forecasts")), 1)

    def test_same_real_match_under_two_ids_is_a_config_precondition(self):
        # Documented precondition: one calendar provider assigns canonical IDs. Two IDs for
        # one match are not detected; this pins the behaviour so a change is noticed.
        f, rows = build(T, T + timedelta(hours=2))
        rows["fixture"].append({**rows["fixture"][0], "match_id": "future-alt",
                                **evidence("fixtures", "future-alt", T)})
        r = self.run_engine(T, rows)
        self.assertEqual(r["predictions_added"], 2)

    def test_odds_observed_after_kickoff_rejected_and_not_stored(self):
        k = T - timedelta(minutes=30)
        f, rows = build(T, k)
        late = [{**evidence("book", f"late-{b}", T - timedelta(minutes=10 - i)), **f, "bookmaker": b,
                 "market": "1X2_FT", "decimal": [2.0, 3.5, 4.0]} for i, b in enumerate(("a", "b"))]
        at_ko = {**evidence("book", "at-ko", k), **f, "bookmaker": "c", "market": "1X2_FT", "decimal": [2.0, 3.5, 4.0]}
        rows["market"] = late + [at_ko]
        r = self.run_engine(T, rows)
        self.assertEqual(r["rejected_input_rows"].get("market"), 3)
        self.assertEqual(self.db_rows("SELECT count(*) FROM evidence WHERE kind='market'")[0][0], 0)
        self.assertEqual(r["predictions_added"], 0)

    def test_forecast_never_issued_at_or_after_kickoff(self):
        for delta, expected in ((timedelta(seconds=-1), 1), (timedelta(0), 0), (timedelta(minutes=1), 0)):
            with self.subTest(delta=delta):
                for n in ("shadow.sqlite3", "daily.json"):
                    (self.root / n).unlink(missing_ok=True)
                k = T + timedelta(hours=1)
                now = k + delta
                f, rows = build(now - timedelta(minutes=1), k)
                rows["generated_at"] = dt(now)
                r = self.run_engine(now, rows)
                self.assertEqual(r["predictions_added"], expected)
                for p in r["predictions_today"]:
                    self.assertLess(datetime.fromisoformat(p["issued"]), datetime.fromisoformat(p["kickoff"]))

    def test_dst_end_rome_day_last_sunday_october(self):
        # 2026-10-25: CEST->CET at 01:00 UTC. 22:30Z is 23:30 Rome on the 25th, 23:30Z is the 26th.
        now = datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc)
        f, rows = build(now, datetime(2026, 10, 25, 22, 30, tzinfo=timezone.utc))
        g, more = build(now, datetime(2026, 10, 25, 23, 30, tzinfo=timezone.utc), key="tomorrow", home="h2", away="a2")
        rows["fixture"] += more["fixture"]
        rows["result"] += more["result"]
        r = self.run_engine(now, rows)
        self.assertEqual(r["day"], "2026-10-25")
        # Both fixtures are candidates (today and tomorrow); only the 25th counts as today.
        self.assertEqual(r["calendar_count"], 2)
        self.assertEqual([p["match_id"] for p in r["predictions_today"]], ["future"])

    def test_dst_end_just_after_rome_midnight(self):
        now = datetime(2026, 10, 24, 22, 30, tzinfo=timezone.utc)  # 00:30 CEST on the 25th
        f, rows = build(now, datetime(2026, 10, 25, 8, 0, tzinfo=timezone.utc))
        r = self.run_engine(now, rows)
        self.assertEqual(r["day"], "2026-10-25")
        self.assertEqual(r["predictions_added"], 1)
        self.assertEqual(r["fully_scanned"], ["BL1"])
