"""Scenario 5: configuration faults must fail closed, before network."""
from datetime import timedelta
import io
import json
from unittest.mock import patch

import ff_daily_autonomous as auto
import ff_daily_fdcouk as fdcouk
import ff_daily_odds as odds
from fault_tests.base import Base, build, dt, evidence, T
from fault_tests.test_operations import Auto

ODDS = {"region": "eu", "monthly_request_cap": 10, "sports": {"BL1": "soccer_germany_bundesliga"},
        "team_aliases": {"BL1": {"Home FC": "h", "Away FC": "a"}}}
CSV = {"competitions": ["BL1"], "team_aliases": {"BL1": {"Home FC": "h", "Away FC": "a"}}}


class AutonomousConfig(Auto):
    def refuse(self):
        with patch.object(fdcouk, "get", lambda *a: self.fail("network")), \
             patch.object(odds, "get", lambda *a: self.fail("network")):
            with self.assertRaises(ValueError):
                self.run_job()
        self.assertEqual(self.calls, [])

    def test_unreviewed_feed_provider(self):
        self.config["feeds"].append({"provider": "rogue", "url": "https://rogue.example/feed"})
        self.save()
        self.refuse()

    def test_feed_approved_in_future(self):
        self.policy["sources"][0]["approved_at"] = dt(T + timedelta(days=1))
        self.save()
        self.refuse()

    def test_odds_config_without_raw_archive_permission(self):
        for key, provider, cfg in (("odds", odds.PROVIDER, ODDS), ("fdcouk_odds", fdcouk.PROVIDER, CSV)):
            with self.subTest(key=key):
                self.config = {k: v for k, v in self.config.items() if k not in ("odds", "fdcouk_odds")}
                self.config[key] = cfg
                self.policy["sources"] = [s for s in self.policy["sources"] if s["provider"] != provider]
                self.policy["sources"].append({"provider": provider, "origin_group": provider, "uses": ["market"],
                                               "approved_at": dt(T - timedelta(days=5)), "review_ref": "s"})
                self.save()
                self.refuse()

    def test_odds_approval_in_future(self):
        self.config["fdcouk_odds"] = CSV
        self.policy["sources"].append({"provider": fdcouk.PROVIDER, "origin_group": "csv", "uses": ["market"],
                                       "archive_raw": True, "approved_at": dt(T + timedelta(hours=1)), "review_ref": "s"})
        self.save()
        self.refuse()

    def test_feed_cannot_speak_for_another_provider(self):
        self.docs["club"]["result"] = [{**r, "provider": "club"} for r in self.data["result"][:2]]
        h = self.run_job()
        self.assertEqual(h["feeds"]["club"]["status"], "partial")


class EngineConfig(Base):
    def test_rows_from_unreviewed_provider_rejected(self):
        f, rows = build(T, T + timedelta(hours=2))
        for r in rows["result"]:
            r.update(provider="rogue")
        r = self.run_engine(T, rows)
        self.assert_no_model_forecast(r)
        self.assertEqual(r["rejected_input_rows"]["result"], len(rows["result"]))

    def test_rows_observed_before_approval_rejected(self):
        for s in self.policy["sources"]:
            if s["provider"] == "beta":
                s["approved_at"] = dt(T)
        self.save_policy()
        f, rows = build(T, T + timedelta(hours=2))
        r = self.run_engine(T, rows)
        self.assert_no_model_forecast(r)

    def test_provider_role_mismatch(self):
        f, rows = build(T, T + timedelta(hours=2))
        for q in rows["market"]:
            q["provider"] = "alpha"  # result-only provider claiming market rows
        r = self.run_engine(T, rows)
        self.assertEqual(r["rejected_input_rows"]["market"], len(rows["market"]))

    def test_naive_approval_timestamp_refused(self):
        self.policy["sources"][0]["approved_at"] = "2026-01-01T00:00:00"
        self.save_policy()
        f, rows = build(T, T + timedelta(hours=2))
        with self.assertRaises(ValueError):
            self.run_engine(T, rows)
        self.assertFalse((self.root / "daily.json").exists())

    def test_same_upstream_two_wrappers_not_independent(self):
        for s in self.policy["sources"]:
            if s["provider"] == "beta":
                s["origin_group"] = "alpha"
        self.save_policy()
        f, rows = build(T, T + timedelta(hours=2))
        self.assert_no_model_forecast(self.run_engine(T, rows))


class Aliases(Base):
    def test_csv_two_names_one_team_refused(self):
        with self.assertRaises(ValueError):
            fdcouk.validate({"competitions": ["BL1"], "team_aliases": {"BL1": {"Inter": "fd-108", "Internazionale": "fd-108"}}})

    def test_odds_two_names_one_team_refused(self):
        cfg = {**ODDS, "team_aliases": {"BL1": {"Bayern Munich": "fd-5", "Bayern Munich II": "fd-5", "Dortmund": "fd-4"}}}
        with self.assertRaises(ValueError, msg="odds alias table maps two names to one team"):
            odds.validate(cfg)

    def test_odds_wrong_or_swapped_alias_does_not_match(self):
        from datetime import datetime
        k = T + timedelta(hours=6)
        f = {**build(T, k)[0], "status": "SCHEDULED"}
        ev = {"id": "e1", "sport_key": "soccer_x", "commence_time": dt(k), "home_team": "Home FC", "away_team": "Away FC",
              "bookmakers": [{"key": b, "last_update": dt(T), "markets": [{"key": "h2h", "outcomes": [
                  {"name": "Home FC", "price": 2.0}, {"name": "Draw", "price": 3.5}, {"name": "Away FC", "price": 4.0}]}]}
                  for b in ("one", "two")]}
        raw = json.dumps([ev]).encode()
        self.assertEqual(len(odds.decode(raw, "BL1", "soccer_x", [f], {"Home FC": "h", "Away FC": "a"}, T)[0]), 2)
        for aliases in ({"Home FC": "a", "Away FC": "h"}, {"Home FC": "zz", "Away FC": "a"}):
            self.assertEqual(odds.decode(raw, "BL1", "soccer_x", [f], aliases, T)[0], [])

    def test_odds_quote_after_kickoff_or_stale_upstream_dropped(self):
        k = T + timedelta(hours=6)
        f = {**build(T, k)[0], "status": "SCHEDULED"}
        def ev(update):
            return {"id": "e1", "sport_key": "soccer_x", "commence_time": dt(k), "home_team": "Home FC",
                    "away_team": "Away FC", "bookmakers": [{"key": b, "last_update": dt(update), "markets": [
                        {"key": "h2h", "outcomes": [{"name": "Home FC", "price": 2.0}, {"name": "Draw", "price": 3.5},
                                                    {"name": "Away FC", "price": 4.0}]}]} for b in ("one", "two")]}
        al = {"Home FC": "h", "Away FC": "a"}
        self.assertEqual(odds.decode(json.dumps([ev(k)]).encode(), "BL1", "soccer_x", [f], al, k)[0], [])
        self.assertEqual(odds.decode(json.dumps([ev(T - timedelta(hours=7))]).encode(), "BL1", "soccer_x", [f], al, T)[0], [])
