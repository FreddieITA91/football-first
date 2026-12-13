import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import ff_notify as notify


def row(rid, **kw):
    base = {"id": rid, "origin": "live", "date": "2026-12-10", "time": "21:00", "home": "Milan", "away": "Sunderland",
            "competition": "Europa League", "pick": None, "pick_p": None, "hit": None, "verdict": "no_price",
            "odds": None, "min_odds": None, "score_ft": None}
    return {**base, **kw}


class Notify(unittest.TestCase):
    TODAY = date(2026, 12, 10)

    def test_new_changed_and_settled(self):
        old = {"rows": [row("a"), row("b", pick="1X", pick_p=.54), row("c", pick="1", pick_p=.6),
                        row("old", date="2026-12-01", pick="2", pick_p=.6)]}
        new = {"rows": [row("a", pick="Casa over 1.5 gol", pick_p=.57, min_odds=1.85),
                        row("b", pick="X2", pick_p=.71), row("c", pick="1", pick_p=.6, hit=1, score_ft="2-0"),
                        row("old", date="2026-12-01", pick="2", pick_p=.6, hit=0),  # Too old: ignored.
                        row("rep", origin="replay", pick="1", pick_p=.6)]}  # Not live: ignored.
        texts = notify.messages(old, new, self.TODAY)
        self.assertEqual(len(texts), 3)
        self.assertIn("🎯 <b>Casa over 1.5 gol</b> · 57%", texts[0])
        self.assertIn("Giocabile da quota <b>1.85</b>", texts[0])
        self.assertIn("🏆 <b>EUROPA LEAGUE</b>", texts[0])
        self.assertIn("<s>1X 54%</s>\n🎯 <b>X2</b> · 71%", texts[1])
        self.assertIn("✅ Milan <b>2-0</b> Sunderland\n      ↳ 1 60%", texts[2])
        self.assertIn("1/1 presi", texts[2])
        lineup = row("x", pick="1", pick_p=.6, home="A&B", analysis={"news": ["Rossi: knee", "Modulo 4-3-3. Titolari: …"]})
        text = notify.messages({"rows": []}, {"rows": [lineup]}, self.TODAY)[0]
        self.assertIn("A&amp;B", text)  # Names are escaped for Telegram HTML.
        self.assertIn("🩹 Assenti: Rossi\n", text + "\n")
        self.assertEqual(notify.messages(new, new, self.TODAY), [])

    def test_results_wait_for_the_evening_digest(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        rome = lambda h, m: datetime(2026, 12, 10, h, m, tzinfo=ZoneInfo("Europe/Rome"))
        old = {"rows": [row("a", pick="1", pick_p=.6), row("b", pick="2", pick_p=.6)]}
        new = {"rows": [row("a", pick="1", pick_p=.6, hit=1, score_ft="2-0"),
                        row("b", pick="2", pick_p=.6, hit=0, score_ft="1-1")]}
        state = {"announced": []}
        self.assertEqual(notify.messages(old, new, self.TODAY, state, rome(15, 3)), [])
        self.assertEqual(state["announced"], [])
        texts = notify.messages(old, new, self.TODAY, state, rome(23, 53))
        self.assertEqual(len(texts), 1)
        self.assertIn("1/2 presi", texts[0])
        self.assertEqual(sorted(state["announced"]), ["a", "b"])
        self.assertEqual(notify.messages(old, new, self.TODAY, state, rome(23, 53)), [])  # Not repeated.
        late = {"announced": []}  # A missed evening: sent in the next run.
        self.assertEqual(len(notify.messages(old, new, date(2026, 12, 11), late, rome(8, 3))), 1)

    def test_long_messages_are_split_on_lines(self):
        text = "\n".join("x" * 100 for _ in range(100))
        parts = list(notify.chunks(text))
        self.assertTrue(all(len(p) <= notify.LIMIT for p in parts))
        self.assertEqual("\n".join(parts), text)

    def test_needs_secrets_and_a_previous_page(self):
        sent = []
        with tempfile.TemporaryDirectory() as d:
            new = Path(d, "new.json")
            new.write_text(json.dumps({"today": "2026-12-10", "rows": [row("a", pick="1", pick_p=.6)]}))
            with mock.patch.dict(os.environ, {}, clear=True):
                notify.main([str(Path(d, "missing.json")), str(new)], post=lambda u, b: sent.append(b))
            with mock.patch.dict(os.environ, {"FF_TELEGRAM_TOKEN": "t", "FF_TELEGRAM_CHAT": "1"}):
                notify.main([str(Path(d, "missing.json")), str(new)], post=lambda u, b: sent.append(b))
                self.assertEqual(sent, [])
                old = Path(d, "old.json")
                old.write_text(json.dumps({"rows": [row("a")]}))
                notify.main([str(old), str(new)], post=lambda u, b: sent.append(b))
        self.assertEqual(len(sent), 1)
        with mock.patch.dict(os.environ, {"FF_TELEGRAM_TOKEN": "t", "FF_TELEGRAM_CHAT": "1"}):
            self.assertEqual(notify.main(["--test"], post=lambda u, b: sent.append(b)), 0)
        self.assertIn("notifiche+attive", sent[-1].decode())


if __name__ == "__main__":
    unittest.main()
