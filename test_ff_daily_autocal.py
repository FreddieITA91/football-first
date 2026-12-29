import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import ff_daily_autocal as autocal
import ff_daily_markets as markets
import ff_daily_select as select
import ff_notify as notify

NOW = datetime(2026, 12, 27, 23, 0, tzinfo=timezone.utc)
SUNDAY = "2026-12-27"


def picks(family, raw, hit_rate, n, start, days):
    """n picks spread over `days` days from `start`, a share hit_rate of them landed."""
    out = []
    for i in range(n):
        d = date.fromisoformat(start) + timedelta(days=i * days // n)
        out.append({"date": d.isoformat(), "family": family, "raw": raw, "hit": int((i * hit_rate) % 1 + hit_rate >= 1)})
    return out


class AutoCal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        select.use_auto(None)
        self.tmp.cleanup()

    def test_runs_on_sunday_night_once_a_week_and_catches_up_a_missed_one(self):
        self.assertTrue(autocal.due(None, SUNDAY))
        self.assertFalse(autocal.due(None, "2026-12-28"))  # First run waits for a Sunday.
        done = {"history": [{"day": SUNDAY}]}
        self.assertFalse(autocal.due(done, SUNDAY))
        self.assertFalse(autocal.due(done, "2027-01-02"))
        self.assertTrue(autocal.due(done, "2027-01-03"))
        self.assertTrue(autocal.due(done, "2027-01-04"))  # The Sunday run was missed.
        self.assertFalse(autocal.due({"history": [{"day": "2027-01-04"}]}, "2027-01-10"))

    def test_family_that_lands_above_its_figure_moves_up_by_at_most_one_step(self):
        rows = picks("Gol squadra", 0.66, 0.85, 200, "2026-11-01", 42) + picks("Gol squadra", 0.66, 0.85, 60, "2026-12-14", 14)
        before = select.shown_probability(0.66, "Gol squadra")
        entry = autocal.update(self.dir, NOW, SUNDAY, rows=rows)
        self.assertTrue(entry["kept"], entry["reason"])
        shift = entry["shift"]["Gol squadra"]
        self.assertGreater(shift, 0)
        self.assertLessEqual(shift, autocal.STEP + 1e-9)
        self.assertTrue(any(c.startswith("Gol squadra: correzione") for c in entry["changes"]))
        saved = json.loads((self.dir / autocal.FILE).read_text(encoding="utf-8"))
        self.assertEqual(saved["shift"], entry["shift"])
        self.assertEqual(saved["history"][-1]["day"], SUNDAY)
        self.assertGreater(select.shown_probability(0.66, "Gol squadra"), before)  # Installed for the next picks.
        self.assertIsNone(autocal.update(self.dir, NOW, SUNDAY, rows=rows))  # Once a week.

    def test_team_multigol_neither_get_the_family_shift_nor_teach_it(self):
        plain = select.shown_probability(0.66, "Gol squadra")
        select.use_auto({"shift": {"Gol squadra": 0.3}})
        self.assertEqual(select.shown_probability(0.66, "Gol squadra", key="away_multigol_1-3"), plain)
        self.assertGreater(select.shown_probability(0.66, "Gol squadra", key="home_over_0.5"), plain)
        select.use_auto(None)
        others = [{**x, "key": "home_over_0.5"} for x in picks("Gol squadra", 0.66, 0.75, 100, "2026-11-01", 50)]
        multigol = [{**x, "key": "home_multigol_1-3"} for x in picks("Gol squadra", 0.66, 0.2, 100, "2026-11-01", 50)]
        self.assertEqual(autocal.fit(others + multigol, {}), autocal.fit(others, {}))
        self.assertEqual(autocal.fit(multigol, {}), {})

    def test_choose_leaves_a_multigol_pick_at_its_estimate(self):
        probs = {"away_multigol_1-3": 0.72, "home_over_0.5": 0.80}
        rates = {"away_multigol_1-3": 0.60, "home_over_0.5": 0.70}
        def shown():
            c = select.choose("XX", probs, rates=rates)
            return {r["key"]: r["probability"] for r in [c["chosen"], *c["alternatives"]]}
        before = shown()
        select.use_auto({"shift": {"Gol squadra": 0.1}})
        after = shown()
        self.assertEqual(after["away_multigol_1-3"], before["away_multigol_1-3"])
        self.assertGreater(after["home_over_0.5"], before["home_over_0.5"])

    def test_live_weight_grows_with_the_number_of_picks(self):
        few = autocal.fit(picks("1X2", 0.72, 0.68, 40, "2026-11-01", 50), {})
        many = autocal.fit(picks("1X2", 0.72, 0.68, 600, "2026-11-01", 50), {})
        self.assertLess(few["1X2"], 0)
        self.assertLess(abs(few["1X2"]), abs(many["1X2"]))
        self.assertGreaterEqual(many["1X2"], -autocal.STEP - 1e-9)
        self.assertEqual(autocal.fit(picks("BTTS", 0.7, 0.2, 10, "2026-11-01", 50), {}), {})  # Too few to move.

    def test_too_few_recent_or_older_picks_keep_the_previous_correction(self):
        old = picks("Gol squadra", 0.66, 0.85, 200, "2026-10-01", 40)  # Nothing in the last two weeks.
        entry = autocal.update(self.dir, NOW, SUNDAY, rows=old)
        self.assertFalse(entry["kept"])
        self.assertIn("ultime 2 settimane", entry["reason"])
        self.assertEqual(entry["shift"], {})
        recent = picks("Gol squadra", 0.66, 0.85, 80, "2026-12-14", 14)
        entry = autocal.update(Path(tempfile.mkdtemp(dir=self.tmp.name)), NOW, SUNDAY, rows=recent)
        self.assertFalse(entry["kept"])
        self.assertIn("troppo pochi", entry["reason"])

    def test_a_correction_that_does_not_hold_on_recent_weeks_is_not_applied(self):
        rows = picks("1X2", 0.70, 0.95, 200, "2026-11-01", 42) + picks("1X2", 0.70, 0.45, 60, "2026-12-14", 14)
        entry = autocal.update(self.dir, NOW, SUNDAY, rows=rows)
        self.assertFalse(entry["kept"])
        self.assertEqual(entry["shift"], {})
        self.assertEqual(json.loads((self.dir / autocal.FILE).read_text(encoding="utf-8"))["shift"], {})

    def test_threshold_moves_two_points_only_on_a_clear_edge(self):
        shown = lambda raw: select.shown_probability(raw, "1X2")
        raw = next(r / 1000 for r in range(600, 700) if 0.65 <= shown(r / 1000) < 0.68)
        good = picks("1X2", raw, 0.85, 60, "2026-11-01", 50)
        self.assertEqual(autocal.thresholds(good, {}, {}), {"1X2": 0.66})
        self.assertEqual(autocal.thresholds(good[:20], {}, {}), {})  # Not enough picks.
        self.assertEqual(autocal.thresholds(picks("1X2", raw, 0.66, 60, "2026-11-01", 50), {}, {}), {})
        raw_hi = next(r / 1000 for r in range(650, 800) if 0.68 <= shown(r / 1000) < 0.72)
        bad = picks("1X2", raw_hi, 0.50, 80, "2026-11-01", 50)
        self.assertEqual(autocal.thresholds(bad, {}, {}), {"1X2": 0.70})
        self.assertEqual(autocal.thresholds(bad, {}, {"1X2": 0.76}), {"1X2": 0.76})  # Upper limit.

    def test_auto_thresholds_feed_the_no_bet_rule(self):
        select.use_auto({"shift": {}, "thresholds": {"1X2": 0.66}})
        self.assertEqual(select.no_bet_threshold("1X2"), 0.66)
        self.assertEqual(select.no_bet_threshold("Gol squadra"), 0.60)
        self.assertEqual(select.no_bet_thresholds(), {"1X2": 0.66, "Gol squadra": 0.60})
        select.use_auto(None)
        self.assertEqual(select.no_bet_threshold("1X2"), select.NO_BET)

    def test_switch_off_in_the_recalibration_file(self):
        saved = select.RECALIBRATION
        try:
            select.RECALIBRATION = {**saved, "auto": {"enabled": False}}
            select.use_auto({"shift": {"1X2": 0.3}})
            self.assertIsNone(select.AUTO)
            self.assertIsNone(autocal.update(self.dir, NOW, SUNDAY, rows=picks("1X2", 0.7, 0.9, 300, "2026-11-01", 56)))
        finally:
            select.RECALIBRATION = saved

    def test_choose_uses_the_live_shift(self):
        probs = {"home": 0.74, "draw": 0.16, "away": 0.10}
        base = select.choose("SA", probs)["chosen"]
        select.use_auto({"shift": {"1X2": -0.2}})
        moved = select.choose("SA", probs)["chosen"]
        self.assertEqual((base["key"], base["side"]), (moved["key"], moved["side"]))  # Ranking unchanged.
        self.assertLess(moved["probability"], base["probability"])

    def test_sunday_report_says_what_changed(self):
        new = {"autocal": {"history": [{"day": SUNDAY, "n": 260, "kept": True, "changes": ["1X2: soglia 68% → 66%"]}]}}
        text = "\n".join(notify.autocal_lines(new, SUNDAY))
        self.assertIn("Ricalibrazione automatica</b> (260 pick verificati)", text)
        self.assertIn("1X2: soglia 68% → 66%", text)
        kept = {"autocal": {"history": [{"day": SUNDAY, "n": 90, "kept": False, "changes": [], "reason": "pochi"}]}}
        text = "\n".join(notify.autocal_lines(kept, SUNDAY))
        self.assertIn("nessuna modifica", text)
        self.assertIn("correzioni invariate: pochi", text)
        self.assertEqual(notify.autocal_lines(new, "2027-01-03"), [])



class ComboRecalibration(unittest.TestCase):
    def tearDown(self):
        markets.use_combo_shift(None)

    def test_moves_towards_the_live_gap_slowly_and_hides_a_combo_without_edge(self):
        key = "combo_1x_u3.5"
        prior = markets.COMBOS[key][2]
        rows = [{"date": "2026-12-01", "key": key, "p": 0.6, "hit": int(i < 400)} for i in range(1000)]  # Landed 40%: -20 points.
        new = autocal.combo_fit(rows, {})
        self.assertAlmostEqual(new[key], round(prior - autocal.COMBO_STEP, 4))  # At most COMBO_STEP a week.
        self.assertEqual(autocal.combo_fit(rows[:autocal.COMBO_MIN - 1], {}), {})  # Too few: unchanged.
        markets.use_combo_shift(new)
        self.assertEqual(markets.combo_shift(key), new[key])
        m = markets.score_matrix(1.5, 0.9, -0.1)
        self.assertIn(key, markets.combo_models(m))
        self.assertNotIn(key, markets.combos(m))  # Correction at or under zero: no longer shown.
        markets.use_combo_shift(None)
        self.assertEqual(markets.combo_shift(key), prior)

    def test_weekly_update_saves_and_reports_combo_corrections(self):
        import tempfile
        from datetime import datetime, timezone
        rows = [{"date": "2026-12-20", "key": "home_multigol_1-2", "p": 0.58, "hit": 1} for _ in range(200)]
        with tempfile.TemporaryDirectory() as d:
            e = autocal.update(d, datetime(2026, 12, 20, 23, tzinfo=timezone.utc), "2026-12-20", rows=[], combos=rows)
            data = autocal.load(d)
        self.assertGreater(data["combo_shift"]["home_multigol_1-2"], markets.COMBOS["home_multigol_1-2"][2])
        self.assertTrue(any("Casa multigol 1-2" in c for c in e["changes"]))
        self.assertEqual(e["combos"]["home_multigol_1-2"]["n"], 200)


if __name__ == "__main__":
    unittest.main()
