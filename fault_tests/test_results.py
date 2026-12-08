"""Scenario 3: results that change, arrive late or disagree."""
from datetime import timedelta
from fault_tests.base import Base, build, dt, evidence, result, T


class Results(Base):
    def forecast(self):
        k = T + timedelta(hours=2)
        f, rows = build(T, k)
        self.assertEqual(self.run_engine(T, rows)["predictions_added"], 1)
        return f, k

    def settle(self, at, rows):
        return self.run_engine(at, {"generated_at": dt(at), "result": rows})

    def test_score_corrected_afterwards_is_not_scored_with_stale_value(self):
        f, k = self.forecast()
        end = k + timedelta(hours=3)
        b = self.settle(end, [result(f, "alpha", end, [2, 1]), result(f, "beta", end, [2, 1])])
        self.assertEqual(b["scored_history"], 1)
        later = end + timedelta(hours=6)
        c = self.settle(later, [result(f, "alpha", later, [1, 1]), result(f, "beta", later, [1, 1])])
        # Either quarantine or re-grade on the corrected score; never keep grading 2-1.
        graded = [s for s in c["settled_recent"] if s["match_id"] == "future"]
        self.assertTrue(not graded or graded[0]["score"] == [1, 1], graded)

    def test_conflicting_result_same_provider_same_instant_quarantined(self):
        f, k = self.forecast()
        end = k + timedelta(hours=3)
        a1 = result(f, "alpha", end, [2, 1])
        a2 = {**result(f, "alpha", end, [0, 0]), "payload_hash": "f" * 64}
        c = self.settle(end, [a1, a2, result(f, "beta", end, [2, 1])])
        self.assertEqual(c["scored_history"], 0)
        self.assertIn("future", c["quarantined_result_ids"])

    def test_result_days_late_after_skipped_cron_is_scored_and_no_backfill(self):
        f, k = self.forecast()
        # Cron down for four days. A fixture played on day 2 was never seen pre-match.
        gap = T + timedelta(days=4)
        missed, missed_rows = build(T + timedelta(days=2), T + timedelta(days=2, hours=3), key="missed", home="m1", away="m2")
        late = [result(f, "alpha", gap), result(f, "beta", gap)]
        late += [result(missed, p, gap) for p in ("alpha", "beta")]
        fx = [{**missed_rows["fixture"][0], **evidence("fixtures", "missed", gap)}]
        r = self.run_engine(gap, {"generated_at": dt(gap), "result": late, "fixture": fx})
        self.assertEqual(r["scored_history"], 1)
        self.assertEqual(r["predictions_added"], 0)
        ids = [i for (i,) in self.db_rows("SELECT id FROM forecasts")]
        self.assertEqual(ids, ["future"])
        self.assertIn(T.date().isoformat(), r["recent_days"])

    def test_result_kicked_off_before_issue_time_not_scored(self):
        f, k = self.forecast()
        end = k + timedelta(hours=3)
        rows = []
        for p in ("alpha", "beta"):
            r = result(f, p, end)
            r["actual_kickoff"] = dt(T - timedelta(minutes=1))  # really started before the forecast
            rows.append(r)
        self.assertEqual(self.settle(end, rows)["scored_history"], 0)

    def test_regulation_score_shape_enforced(self):
        f, k = self.forecast()
        end = k + timedelta(hours=3)
        bad = []
        for p, mutate in (("alpha", {"score": [2, 1, 4]}), ("beta", {"status": "AWARDED"})):
            bad.append({**result(f, p, end), **mutate})
        r = self.settle(end, bad)
        self.assertEqual(r["rejected_input_rows"].get("result"), 2)
        self.assertEqual(r["scored_history"], 0)

    def test_timing_disagreement_over_60s_quarantined(self):
        f, k = self.forecast()
        end = k + timedelta(hours=3)
        b = result(f, "beta", end)
        b["final_at"] = dt(k + timedelta(minutes=113))
        r = self.settle(end, [result(f, "alpha", end), b])
        self.assertEqual(r["scored_history"], 0)
        self.assertIn("future", r["quarantined_result_ids"])

    def test_scoring_uses_extra_time_free_score_from_fd(self):
        from datetime import datetime, timezone
        import json
        from ff_daily_fd import decode_results
        now = datetime(2026, 12, 3, 20, tzinfo=timezone.utc)
        rows = []
        for i, (dur, ft, rt) in enumerate((("EXTRA_TIME", (3, 2), (1, 1)), ("PENALTY_SHOOTOUT", (5, 4), (0, 0)))):
            rows.append({"id": 100 + i, "competition": {"code": "CL"}, "season": {"startDate": "2026-08-01"},
                         "utcDate": dt(now - timedelta(hours=4)), "status": "FINISHED", "homeTeam": {"id": 1},
                         "awayTeam": {"id": 2}, "score": {"duration": dur, "fullTime": dict(zip(("home", "away"), ft)),
                                                          "regularTime": dict(zip(("home", "away"), rt))}})
        out = {r["match_id"]: r["score"] for r in decode_results(json.dumps({"matches": rows}).encode(), "CL", now)}
        self.assertEqual(out, {"fd-100": [1, 1], "fd-101": [0, 0]})

    def test_fd_duplicate_result_in_one_payload_with_different_scores(self):
        from datetime import datetime, timezone
        import json
        from ff_daily_fd import decode_results
        now = datetime(2026, 12, 3, 20, tzinfo=timezone.utc)
        base = {"id": 7, "competition": {"code": "SA"}, "season": {"startDate": "2026-08-01"},
                "utcDate": dt(now - timedelta(hours=4)), "status": "FINISHED", "homeTeam": {"id": 1},
                "awayTeam": {"id": 2}}
        rows = [{**base, "score": {"fullTime": {"home": 2, "away": 0}}},
                {**base, "score": {"fullTime": {"home": 0, "away": 2}}}]
        out = decode_results(json.dumps({"matches": rows}).encode(), "SA", now)
        self.assertEqual(out, [], "provider contradicted itself; first copy silently trusted")
