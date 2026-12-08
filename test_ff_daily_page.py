from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

import ff_daily_markets as markets
import ff_daily_page as page

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)


def forecast(mid="fd-1", kickoff=NOW + timedelta(hours=8), pick="home"):
    matrix = markets.score_matrix(1.6, 1.0, -0.05)
    goals = markets.goal_markets(matrix)
    return {"match_id": mid, "competition": "SA", "home": "fd-10", "away": "fd-20",
            "kickoff": kickoff.isoformat(), "issued": (NOW - timedelta(hours=1)).isoformat(),
            "applied": "blend", "pick": pick,
            "profiles": {"blend": {"home": .5, "draw": .28, "away": .22, "total_ge_3": .48, "both_score": .5}},
            "markets": {"goals_source": "blend", "goals": {k: v for k, v in goals.items() if k not in ("home", "draw", "away")},
                        "corners": {"expected": [5.5, 4.1], "probabilities": markets.count_markets("corners", 5.5, 4.1)},
                        "cards": None}}


class Page(unittest.TestCase):
    def test_upcoming_forecast_with_names_and_markets(self):
        text = page.render({"active_profile": "blend", "scored_history": 0, "skips": {"not_eligible": 2}},
                           {"fd-1": forecast()}, {"fd-10": "Inter", "fd-20": "Milan"}, NOW)
        self.assertIn("| 12/12 19:00 | SA | Inter – Milan | 50% | 28% | 22% | **1** |", text)
        self.assertIn("| 1 ◀ | 50% | 2.00 |", text)
        self.assertIn("Over 3.5 gol", text)
        self.assertNotIn("Over 2.5 gol", text)  # Shown once, in the main table.
        self.assertIn("Over 9.5 angoli", text)
        self.assertNotIn("cartellini |", text)  # No card model for this match.
        self.assertIn("2 già iniziate, finite o non programmate", text)
        self.assertIn("Non sono consigli di scommessa", text)

    def test_settled_rows_and_old_forecasts_leave_the_upcoming_table(self):
        old = forecast(kickoff=NOW - timedelta(days=1))
        settled = {"match_id": "fd-1", "kickoff": old["kickoff"], "score": [2, 1], "outcome": "home",
                   "applied": "blend", "pick": "home", "losses": {"blend": {"brier": .37}}}
        report = {"active_profile": "blend", "scored_history": 1,
                  "recent_days": {"2026-12-11": {"settled": [settled]}},
                  "secondary_markets": {"by_family": {"goals": {"brier": .2, "sample": 30}}}}
        text = page.render(report, {"fd-1": old}, {}, NOW)
        self.assertIn("Nessun pronostico aperto", text)
        self.assertIn("| 11/12 | fd-10 – fd-20 | 2-1 | 1 | ✅ | 0.370 |", text)
        self.assertIn("1/1 pick corretti", text)
        self.assertIn("Mercati goals: Brier medio 0.2000 su 30", text)

    def test_revised_forecast_shows_first_estimate_and_revision_scores(self):
        f = forecast()
        f["early"] = {"issued": (NOW - timedelta(hours=20)).isoformat(), "applied": "base", "pick": "draw",
                      "profiles": {"base": {"home": .36, "draw": .37, "away": .27}}}
        report = {"skips": {"revised": 1, "already_issued": 2},
                  "revisions": {"settled": 4, "early_brier": .61, "revised_brier": .58, "pick_changed": 1,
                                "early_hits": 1, "revised_hits": 2}}
        text = page.render(report, {"fd-1": f}, {}, NOW)
        self.assertIn("**1** ↻ |", text)
        self.assertIn("Prima stima (11/12 15:00): 1 36% · X 37% · 2 27%, pick X.", text)
        self.assertIn("Pronostici rivisti in questo ciclo: 1", text)
        self.assertIn("2 pronostico già emesso", text)
        self.assertNotIn("revised", text)
        self.assertIn("Brier prima stima 0.610, dopo revisione 0.580; pick cambiati 1, corretti 1 → 2.", text)

    def test_empty_state(self):
        text = page.render({}, {}, {}, NOW)
        self.assertIn("Nessuna partita pronosticata è ancora stata valutata", text)
        self.assertIn("Ancora nessun dato valutato", text)

    def test_team_names_from_raw_payloads_skip_bad_files(self):
        with tempfile.TemporaryDirectory() as d:
            raw = Path(d, "raw-fd")
            raw.mkdir()
            (raw / ("a" * 64 + ".json")).write_text(json.dumps({"matches": [
                {"homeTeam": {"id": 10, "shortName": "Inter", "name": "FC Internazionale"},
                 "awayTeam": {"id": 20, "name": "AC  Milan|X"}}]}), encoding="utf-8")
            (raw / ("b" * 64 + ".json")).write_text("{broken", encoding="utf-8")
            self.assertEqual(page.team_names(d), {"fd-10": "Inter", "fd-20": "AC Milan/X"})
            self.assertEqual(page.team_names(Path(d, "missing")), {})

    def test_write_is_atomic_file(self):
        with tempfile.TemporaryDirectory() as d:
            page.write(d, "ciao\n")
            self.assertEqual(Path(d, page.PAGE).read_text(encoding="utf-8"), "ciao\n")
            self.assertEqual([p.name for p in Path(d).iterdir()], [page.PAGE])


if __name__ == "__main__":
    unittest.main()
