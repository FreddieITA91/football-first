import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import ff_live as live

NOW = datetime(2026, 12, 10, 20, 30, tzinfo=timezone.utc)


def row(rid, mid, kickoff="2026-12-10T20:00:00+00:00", **kw):
    return {"id": rid, "match_id": mid, "origin": "live", "kickoff": kickoff, "date": "2026-12-10", "hit": None, **kw}


class Live(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "state" / "checkpoint").mkdir(parents=True)
        (self.root / "state" / "config").mkdir()
        (self.root / "site").mkdir()
        (self.root / "state" / "config" / "autonomous.json").write_text(json.dumps({"bsd": {"daily_budget": 600}}))
        self.engine(100)
        rows = [row("cup", "bsd-77"), row("sa", "fd-5"), row("later", "bsd-90", kickoff="2026-12-10T23:00:00+00:00"),
                row("done", "bsd-91", hit=1)]
        (self.root / "site" / "data.json").write_text(json.dumps({"rows": rows}))
        self.urls = []

    def tearDown(self):
        self.dir.cleanup()

    def engine(self, used):
        (self.root / "state" / "checkpoint" / "bsd-state.json").write_text(
            json.dumps({"day": "2026-12-10", "used": used, "fixtures": {"fd-5": 55}}))

    def fetch(self, url, token):
        self.urls.append(url)
        return json.dumps({"results": [{"id": 77, "home_score": 1, "away_score": 0, "current_minute": 31,
                                        "period": "1st half"},
                                       {"id": 999, "home_score": 3, "away_score": 3}]}).encode()

    def run_(self, published=None, now=NOW):
        status = live.run(self.root / "state", self.root / "site", published, now, "t" * 40, fetch=self.fetch)
        return status, json.loads((self.root / "site" / "live.json").read_text())

    def test_one_call_for_the_matches_in_play_and_count_carried(self):
        status, out = self.run_()
        self.assertEqual(status, "ok 1/2")
        self.assertEqual(len(self.urls), 1)
        self.assertEqual(out["matches"]["cup"], {"score": [1, 0], "minute": 31, "period": "1st half",
                                                 "at": NOW.isoformat(), "state": "live"})
        self.assertEqual(out["calls"], 1)
        self.assertEqual(out["quota"], {"engine": 100, "live": 1, "limit": 600})
        pub = self.root / "published.json"
        pub.write_text(json.dumps(out))
        self.fetch = lambda url, token: (self.urls.append(url), b'{"results": []}')[1]
        _, out = self.run_(pub)
        self.assertEqual(out["calls"], 2)
        self.assertEqual(out["matches"]["cup"]["state"], "ended")  # Left the live list.
        self.assertEqual(out["matches"]["cup"]["score"], [1, 0])

    def test_engine_budget_comes_first(self):
        self.engine(600 - live.MARGIN - live.PER_MATCH)  # One match ("later") still to come.
        status, out = self.run_()
        self.assertEqual((status, self.urls, out["calls"]), ("budget_reserved_for_engine", [], 0))
        self.engine(10)
        pub = self.root / "published.json"
        pub.write_text(json.dumps({"day": "2026-12-10", "calls": live.LIVE_EXTRA, "matches": {}}))
        self.assertEqual(self.run_(pub)[0], "budget_reserved_for_engine")

    def test_pages_on_until_every_match_is_found(self):
        pages = [{"next": "x", "results": [{"id": 77, "home_score": 0, "away_score": 0}]},
                 {"next": None, "results": [{"id": 55, "home_score": 2, "away_score": 1}]}]
        self.fetch = lambda url, token: (self.urls.append(url), json.dumps(pages[len(self.urls) - 1]).encode())[1]
        status, out = self.run_()
        self.assertEqual((status, out["calls"]), ("ok 2/2", 2))
        self.assertIn("offset=200", self.urls[1])

    def test_beyond_sixty_only_with_half_the_budget_free(self):
        self.assertTrue(live.allowed(59, 500, 600))
        self.assertFalse(live.allowed(59, 541, 600))  # Engine first, always.
        self.assertTrue(live.allowed(60, 200, 600))  # 261 of 600: plenty left.
        self.assertFalse(live.allowed(60, 250, 600))  # 311 of 600: not half free.
        self.assertFalse(live.allowed(80, 10, 600))

    def test_other_answer_shapes_are_read(self):
        self.assertEqual(live.parse([{"event": {"id": 77}, "score": {"home": 2, "away": 1}, "minute": 70}],
                                    {77: "cup"}, "t")["cup"]["score"], [2, 1])
        self.assertEqual(live.parse({"events": [{"event_id": 77, "score": "0-3"}]}, {77: "cup"}, "t")["cup"]["score"],
                         [0, 3])
        self.assertEqual(live.parse({"count": 1, "events": [{"id": 77, "home_score": 2, "away_score": 2, "period": "FT"}]},
                                    {77: "cup"}, "t")["cup"]["state"], "ended")
        self.assertEqual(live.shape({"results": [{"id": 1, "home_score": 0}]}),
                         {"top": ["results"], "item": ["home_score", "id"], "items": 1})

    def test_matches_over_without_a_score_are_read_from_finished_results(self):
        rows = [row("ECL-1", "bsd-77", kickoff="2026-12-10T17:45:00+00:00"),
                row("ECL-2", "bsd-78", kickoff="2026-12-10T17:45:00+00:00"),
                row("ECL-3", "bsd-79", kickoff="2026-12-10T17:45:00+00:00", score_ft="1-0")]
        (self.root / "site" / "data.json").write_text(json.dumps({"rows": rows}))
        self.fetch = lambda url, token: (self.urls.append(url), json.dumps({"events": [
            {"id": 77, "home_score": 0, "away_score": 2, "status": "finished"}]}).encode())[1]
        status, out = self.run_()
        self.assertEqual(status, "idle · recovered 1/2")
        self.assertEqual(len(self.urls), 1)
        self.assertIn("league_id=83", self.urls[0])
        self.assertIn("status=finished", self.urls[0])
        self.assertEqual((out["matches"]["ECL-1"]["score"], out["matches"]["ECL-1"]["state"]), ([0, 2], "ended"))
        pub = self.root / "published.json"
        pub.write_text(json.dumps(out))
        status, out = self.run_(pub)  # ECL-2 still missing: not asked again within RETRY.
        self.assertEqual((len(self.urls), out["calls"]), (1, 1))
        later = NOW + live.RETRY
        status, out = self.run_(pub, now=later)
        self.assertEqual(len(self.urls), 2)

    def test_no_call_when_nothing_is_in_play(self):
        status, out = self.run_(now=datetime(2026, 12, 10, 12, tzinfo=timezone.utc))
        self.assertEqual((status, self.urls), ("idle", []))
        self.assertEqual(out["matches"], {})


if __name__ == "__main__":
    unittest.main()
