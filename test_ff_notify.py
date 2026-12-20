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

    def test_only_strong_picks_are_sent_and_revised(self):
        old = {"rows": [row("a"), row("b", pick="1X", pick_p=.74, strong=1), row("c", pick="1", pick_p=.7),
                        row("w", pick="2", pick_p=.75, strong=1)]}
        new = {"rows": [row("a", pick="Casa over 1.5 gol", pick_p=.77, min_odds=1.35, strong=1),
                        row("b", pick="X2", pick_p=.71, strong=1),
                        row("c", pick="1", pick_p=.72),  # Not strong: page only.
                        row("w", pick="2", pick_p=.75, strong=0),  # No longer strong: withdrawn.
                        row("n", pick="1", pick_p=.62, strong=1, no_bet=1),  # Under the threshold.
                        row("rep", origin="replay", pick="1", pick_p=.8, strong=1)]}  # Not live: ignored.
        texts = notify.messages(old, new, self.TODAY)
        self.assertEqual(len(texts), 2)
        self.assertIn("PRONOSTICI FORTI", texts[0])
        self.assertIn("🎯 <b>Casa over 1.5 gol</b> · 77%", texts[0])
        self.assertIn("🏆 <b>EUROPA LEAGUE</b>", texts[0])
        self.assertNotIn("72%", texts[0])
        self.assertIn("<s>1X 74%</s>\n🎯 <b>X2</b> · 71%", texts[1])
        self.assertIn("⛔ ritirato: ora 2 75%", texts[1])
        lineup = row("x", pick="1", pick_p=.8, strong=1, home="A&B", analysis={"news": ["Rossi: knee", "Modulo 4-3-3. Titolari: …"]})
        text = notify.messages({"rows": []}, {"rows": [lineup]}, self.TODAY)[0]
        self.assertIn("A&amp;B", text)  # Names are escaped for Telegram HTML.
        self.assertIn("🩹 Assenti: Rossi\n", text + "\n")
        self.assertEqual(notify.messages(new, new, self.TODAY), [])

    def test_daily_report_after_the_night_run_only(self):
        rows = [row("a", pick="1", pick_p=.75, strong=1, hit=1, score_ft="2-0"),
                row("b", pick="X2", pick_p=.6, no_bet=1, hit=0, score_ft="1-0", home="Inter"),
                row("c", pick="Casa over 4.5 tiri in porta", pick_p=.7, home="Roma")]
        day = {"engine_generated_at": "2026-12-10T22:56:00+00:00", "health": {"cycle": {"phase": "prematch"}}, "rows": rows}
        self.assertEqual(notify.messages({"rows": rows}, day, self.TODAY), [])  # Results without the night run.
        night = {**day, "health": {"cycle": {"phase": "night"}}}
        (text,) = notify.messages({"rows": rows, "engine_generated_at": "2026-12-10T19:00:00+00:00"}, night, self.TODAY)
        self.assertIn("RESOCONTO</b> · gio 10/12", text)
        self.assertIn("3 partite · presi 1/2 (50%)", text)
        self.assertIn("⭐ forti: 1/1", text)
        self.assertIn("✅ Milan <b>2-0</b> Sunderland\n      ↳ 1 75% ⭐", text)
        self.assertIn("❌ Inter <b>1-0</b>", text)
        self.assertIn("⏳ Roma", text)
        self.assertEqual(notify.messages(night, night, self.TODAY), [])  # Sent once.

    def test_sunday_report_has_the_weekly_check(self):
        rows = [row(f"r{i}", date="2026-12-13", pick="1", pick_p=.75, pick_family="1X2", hit=int(i < 5),
                    score_ft="1-0") for i in range(10)]
        night = {"engine_generated_at": "2026-12-13T22:56:00+00:00", "health": {"cycle": {"phase": "night"}}, "rows": rows}
        (text,) = notify.messages({"rows": rows}, night, date(2026, 12, 13))
        self.assertIn("Controllo settimanale", text)
        self.assertIn("⚠️ 1X2: preso 50% per 75% dichiarato (10 pick, -25 pt)", text)

    def test_long_messages_are_split_on_lines(self):
        text = "\n".join("x" * 100 for _ in range(100))
        parts = list(notify.chunks(text))
        self.assertTrue(all(len(p) <= notify.LIMIT for p in parts))
        self.assertEqual("\n".join(parts), text)

    def test_needs_secrets_and_a_previous_page(self):
        sent = []
        with tempfile.TemporaryDirectory() as d:
            new = Path(d, "new.json")
            new.write_text(json.dumps({"today": "2026-12-10", "rows": [row("a", pick="1", pick_p=.8, strong=1)]}))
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
