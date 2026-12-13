import json
import random
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import ff_dashboard as dash


def row(i, p, hit, family="Tiri", odds=None, origin="replay"):
    return {"id": f"r{i}", "date": f"2026-10-{1 + i % 28:02d}", "time": "20:00", "origin": origin,
            "pick_p": p, "hit": hit, "pick_family": family, "odds": odds,
            "pick_return": round(hit * odds - 1, 3) if odds else None, "strong": int(p > .8),
            "p1": .45, "px": .27, "p2": .28, "score_ft": ["1-0", "1-1", "0-1"][i % 3]}


class DashboardTest(unittest.TestCase):
    def test_platt_identity_when_calibrated(self):
        rng = random.Random(7)
        pairs = [(p, int(rng.random() < p)) for p in (rng.uniform(.5, .9) for _ in range(4000))]
        a, b = dash.fit_platt(pairs)
        self.assertAlmostEqual(a, 0, delta=.2)
        self.assertAlmostEqual(b, 1, delta=.2)

    def test_platt_detects_overconfidence(self):
        rng = random.Random(3)
        pairs = []
        for _ in range(4000):
            p = rng.uniform(.5, .95)
            pairs.append((p, int(rng.random() < .5 + (p - .5) * .5)))  # Truth is half as extreme.
        a, b = dash.fit_platt(pairs)
        self.assertLess(b, .8)
        self.assertLess(dash.scores(pairs, lambda p: dash.sigmoid(a + b * dash.logit(p)))[0], dash.scores(pairs)[0])

    def test_recalibration_needs_twenty_settled(self):
        self.assertNotIn("platt", dash.recalibration([row(i, .7, 1) for i in range(10)], {}, {}))

    def test_recalibration_report(self):
        rng = random.Random(1)
        rows = [row(i, p, int(rng.random() < p - .05), "1X2" if i % 2 else "Tiri", 1.6 if i % 5 == 0 else None)
                for i, p in enumerate(rng.uniform(.55, .85) for _ in range(300))]
        out = dash.recalibration(rows, {}, {})
        self.assertEqual(out["n"], 300)
        self.assertEqual(out["platt"]["holdout"]["n"], 90)
        self.assertEqual({f["family"] for f in out["families"]}, {"1X2", "Tiri"})
        # A bias common to every family is absorbed by Platt: the residual family shifts stay small.
        self.assertTrue(all(abs(f["logit_shift"]) < .2 for f in out["families"]))
        self.assertLess(out["platt"]["in_sample"]["after"][0], out["platt"]["in_sample"]["before"][0])
        self.assertEqual(out["ladder"][0]["priced"], 60)
        self.assertEqual(len(out["bins_after"]), len(out["bins"]))
        self.assertTrue(out["proposals"])
        self.assertIsNotNone(out["temperature_1x2"])

    def test_family_bias_left_after_platt(self):
        rng = random.Random(5)
        rows = []
        for i in range(600):
            p = rng.uniform(.55, .85)
            fam = "Tiri in porta" if i % 3 == 0 else "Tiri"
            truth = p - .15 if fam == "Tiri in porta" else p  # Only one family is over-confident.
            rows.append(row(i, p, int(rng.random() < truth), fam))
        shift = {f["family"]: f["logit_shift"] for f in dash.recalibration(rows, {}, {})["families"]}
        self.assertLess(shift["Tiri in porta"], shift["Tiri"])
        self.assertLess(shift["Tiri in porta"], 0)

    def test_fit_uses_raw_probability(self):
        rows = [row(i, .6, 1) for i in range(30)]
        for r in rows:
            r["pick_raw"] = .9  # Shown probability was recalibrated; the fit must see the raw one.
        out = dash.recalibration(rows, {}, {})
        self.assertAlmostEqual(out["bins"][-1]["pred"], .9)

    def test_coverage_uses_only_active_sources(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "config").mkdir()
            Path(d, "config", "source-policy.json").write_text(json.dumps({"sources": [
                {"provider": "football-data-org", "uses": ["fixture", "result"], "competitions": ["SA", "CL"]},
                {"provider": "api-football", "uses": ["news", "market"], "competitions": ["SA"]},
                {"provider": "bzzoiro-sports-data", "uses": ["news", "market"], "competitions": ["SA", "CL"]}]}))
            Path(d, "config", "autonomous.json").write_text(json.dumps({
                "use_football_data": True, "target_competitions": ["SA", "CL"], "bsd": {"competitions": ["CL"]}}))
            rows = [{"competition": "Serie A", "pick": "1", "hit": 1}, {"competition": "Serie A", "pick": "X", "hit": 0}]
            cov = dash.coverage(d, {"fully_scanned": ["SA"]}, rows)
        by = {c["code"]: c for c in cov["competitions"]}
        self.assertEqual(by["SA"]["market"], [])  # API-Football approved but switched off.
        self.assertEqual(by["CL"]["market"], ["Bzzoiro"])
        self.assertEqual((by["SA"]["picks"], by["SA"]["hit"], by["SA"]["scan"]), (2, .5, "ok"))
        self.assertFalse(by["EL"]["covered"])
        self.assertEqual(by["CL"]["kind"], "coppa")
        self.assertEqual(cov["inactive"], ["API-Football"])

    def test_cups_covered_by_bzzoiro_calendar(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "config").mkdir()
            Path(d, "config", "source-policy.json").write_text(json.dumps({"sources": [
                {"provider": "football-data-org", "uses": ["fixture", "result"], "competitions": ["SA"]},
                {"provider": "bzzoiro-sports-data", "uses": ["news", "market", "fixture", "result"],
                 "competitions": ["SA", "EL", "ECL"]}]}))
            Path(d, "config", "autonomous.json").write_text(json.dumps({
                "use_football_data": True, "target_competitions": ["SA", "EL", "ECL"],
                "bsd": {"competitions": ["SA"], "cups": ["EL", "ECL"]}}))
            by = {c["code"]: c for c in dash.coverage(d, {}, [])["competitions"]}
        self.assertEqual((by["EL"]["fixture"], by["EL"]["result"]), (["Bzzoiro"], ["Bzzoiro"]))
        self.assertTrue(by["ECL"]["covered"])
        self.assertEqual(by["SA"]["fixture"], ["football-data.org"])  # Bzzoiro gives no league calendar.

    def test_clv_of_the_first_pick_from_issue_to_closing_quote(self):
        early = {"issued": "2026-12-10T08:00:00+00:00", "applied": "market_only",
                 "profiles": {"market_only": {"home": .3, "draw": .3, "away": .4}},
                 "markets": {"selection": {"chosen": {"key": "away", "side": "yes", "family": "1X2"}}}}
        p = {**early, "issued": "2026-12-10T19:10:00+00:00", "kickoff": "2026-12-10T20:00:00+00:00", "early": early}
        q = lambda at, d: {"market": "1X2_FT", "observed_at": at, "decimal": d}
        quotes = [q("2026-12-10T07:00:00+00:00", [3.0, 3.0, 3.0]), q("2026-12-10T19:05:00+00:00", [4.0, 3.5, 2.0]),
                  q("2026-12-10T20:30:00+00:00", [9.0, 9.0, 1.1])]  # After kickoff: ignored.
        c = dash.clv(p, quotes)
        closing = (1 / 2.0) / (1 / 4.0 + 1 / 3.5 + 1 / 2.0)
        self.assertAlmostEqual(c["clv"], round(closing / (1 / 3) - 1, 4))
        self.assertGreater(c["clv"], 0)
        no = {**p, "early": {**early, "markets": {"selection": {"chosen": {"key": "away", "side": "no"}}}}}
        self.assertLess(dash.clv(no, quotes)["clv"], 0)  # 1X lost value as the away side shortened.
        unpriced = {**p, "early": {**early, "markets": {"selection": {"chosen": {"key": "home_over_1.5", "side": "yes"}}}}}
        self.assertIsNone(dash.clv(unpriced, quotes))
        self.assertIsNone(dash.clv(p, quotes[:1]))  # No quote after the forecast.
        corners = {**p, "early": {**early, "markets": {"selection": {"chosen": {"key": "corners_over_9.5", "side": "no"}}}}}
        cq = [{"market": "CORNERS9.5_FT", "observed_at": "2026-12-10T07:00:00+00:00", "decimal": [1.9, 1.9]},
              {"market": "CORNERS9.5_FT", "observed_at": "2026-12-10T19:05:00+00:00", "decimal": [2.2, 1.65]}]
        self.assertGreater(dash.clv(corners, cq)["clv"], 0)  # Under 9.5 corners shortened.

    def test_health_counts_failures_and_streak(self):
        runs = [{"at": "2026-12-10T12:30:00Z", "event": "schedule", "conclusion": "failure"},
                {"at": "2026-12-10T12:20:00Z", "event": "schedule", "conclusion": "cancelled"},
                {"at": "2026-12-10T12:10:00Z", "event": "workflow_dispatch", "conclusion": "failure"},
                {"at": "2026-12-10T12:00:00Z", "event": "schedule", "conclusion": "success"},
                {"at": "2026-12-08T12:00:00Z", "event": "schedule", "conclusion": "failure"}]
        with tempfile.TemporaryDirectory() as d:
            h = dash.health(d, runs, datetime(2026, 12, 10, 13, tzinfo=timezone.utc))
        self.assertEqual((h["runs"]["streak"], h["runs"]["day_failed"], h["runs"]["day_total"]), (2, 2, 4))
        self.assertEqual(len(h["runs"]["failures"]), 3)
        page_only = [{"at": "2026-12-10T12:30:00Z", "event": "schedule", "conclusion": "failure",
                      "jobs": ["dashboard-deploy"]}] + runs[2:]
        with tempfile.TemporaryDirectory() as d:
            h = dash.health(d, page_only, datetime(2026, 12, 10, 13, tzinfo=timezone.utc))
        self.assertEqual((h["runs"]["streak"], h["runs"]["day_failed"], h["runs"]["day_page_failed"]), (1, 1, 1))
        self.assertEqual(h["runs"]["failures"][0]["part"], "pubblicazione della pagina")
        self.assertEqual(dash.runs_history(fetch=lambda url: {"workflow_runs": [
            {"created_at": "x", "event": "schedule", "conclusion": None, "status": "in_progress"}]}), [])

    def test_bankroll_flat_and_fractional_kelly(self):
        row = lambda d, hit, o, p: {"date": d, "time": "20:00", "verdict": "play", "hit": hit, "odds": o, "pick_p": p}
        rows = [row("2026-12-01", 1, 2.0, .6), row("2026-12-02", 0, 2.0, .6), row("2026-12-03", 1, 3.0, .3),
                {"date": "2026-12-04", "time": "20:00", "verdict": "no_value", "hit": 1, "odds": 1.5, "pick_p": .7}]
        b = dash.bankroll(rows)
        self.assertEqual(b["n"], 3)
        self.assertAlmostEqual(b["flat"]["units"], 2.0)  # +1, -1, +2 units.
        f = min((.6 * 2 - 1) / 1 * .25, .05)  # 5%
        bank = 1 * (1 + f) * (1 - f)  # Third pick: p*o < 1, no stake.
        self.assertAlmostEqual(b["kelly"]["bank"], round(bank, 4))
        self.assertEqual(dash.bankroll([])["n"], 0)

    def test_revision_stats_on_changed_picks(self):
        rows = [{"first_key": "away", "first_side": "no", "first_hit": 0, "first_p": .55, "pick_key": "home",
                 "pick_side": "no", "hit": 1, "pick_p": .7},
                {"first_key": "btts", "first_side": "yes", "first_hit": 1, "first_p": .6, "pick_key": "btts",
                 "pick_side": "yes", "hit": 1, "pick_p": .6}]
        r = dash.revision_stats(rows)
        self.assertEqual((r["n"], r["changed"], r["first_hit"], r["revised_hit"]), (2, 1, 0, 1))

    def test_template_has_data_slot(self):
        self.assertIn("/*__DATA__*/null", Path(dash.TEMPLATE).read_text(encoding="utf-8"))



class TeamContext(unittest.TestCase):
    def test_table_form_and_next_match_before_kickoff(self):
        import ff_dashboard as dash
        from datetime import datetime, timezone
        res = lambda i, h, a, sc, day, comp="SA": {"match_id": i, "competition": comp, "season": "2026", "home": h,
                                                    "away": a, "score": sc, "kickoff": f"2026-12-{day:02d}T18:00:00+00:00"}
        results = {r["match_id"]: r for r in (res("1", "fd-1", "fd-2", [2, 0], 1), res("2", "fd-3", "fd-1", [1, 1], 5),
                                               res("3", "fd-2", "fd-3", [0, 3], 6), res("4", "bsd-9", "fd-1", [2, 1], 8, "EL"),
                                               res("5", "fd-1", "fd-3", [5, 0], 20))}  # After kickoff: left out.
        fixtures = [{"home": "fd-2", "away": "fd-1", "kickoff": "2026-12-17T18:00:00+00:00", "competition": "SA"}]
        ko = datetime(2026, 12, 13, 18, tzinfo=timezone.utc)
        c = dash.team_context("fd-1", ko, results, fixtures, {"fd-2": "Due"})
        self.assertEqual(c["form"], "VNP")
        self.assertEqual({k: c["table"][k] for k in ("pos", "played", "points", "gd")}, {"pos": 2, "played": 2, "points": 4, "gd": 2})
        self.assertEqual((c["next"]["opponent"], c["next"]["days"], c["next"]["home"]), ("Due", 4, False))


if __name__ == "__main__":
    unittest.main()
