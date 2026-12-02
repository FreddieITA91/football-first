import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from ff_openligadb import BASE, INTERVAL, lock_cache, update
from ff_secondary import collect


class OpenLigaCacheTest(unittest.TestCase):
    def setUp(self):
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.cache = Path(cache.name)
        self.now = 1800000000
        self.request = Mock()
        self.rows = [{"group": {"groupOrderID": 8}}]
        self.marker = "2026-11-02T10:24:43"
        self.contact = "test@example.invalid"

    def update(self, matchday=8):
        with lock_cache(self.cache, Path.cwd()) as p:
            return update(p, 2026, matchday, self.contact, clock=lambda: self.now,
                          jitter=lambda low, high: low, sleep=lambda _: None, request=self.request)

    def test_change_marker_and_cached_observation(self):
        self.request.side_effect = [self.marker, self.rows, self.marker,
                                    "2026-11-02T10:25:43", self.rows]
        rows, first_seen, status = self.update()
        self.assertEqual((rows, first_seen, status), (self.rows, self.now, "fetched"))
        self.assertEqual([x.args[0] for x in self.request.call_args_list],
                         [f"{BASE}/getlastchangedate/bl1/2026/8",
                          f"{BASE}/getmatchdata/bl1/2026/8"])
        self.assertEqual(self.update()[2], "cached")
        self.assertEqual(self.update(matchday=9), ([], None, "waiting"))
        self.assertEqual(self.request.call_count, 2)
        self.now += INTERVAL + 120
        self.assertEqual(self.update(), (self.rows, first_seen, "unchanged"))
        self.assertEqual(self.request.call_count, 3)
        self.now += INTERVAL + 120
        self.assertEqual(self.update(), (self.rows, self.now, "fetched"))
        self.assertEqual(self.request.call_count, 5)

    def test_429_and_server_failure_preserve_cache_and_apply_backoff(self):
        self.request.side_effect = [self.marker, self.rows,
                                    HTTPError(BASE, 429, "", {"Retry-After": "24000"}, None),
                                    HTTPError(BASE, 503, "", {}, None)]
        first = self.update()[1]
        self.now += INTERVAL + 120
        self.assertEqual(self.update(), (self.rows, first, "unavailable_cached"))
        self.now += INTERVAL + 120
        self.assertEqual(self.update(), (self.rows, first, "cached"))
        self.now += 3000
        self.assertEqual(self.update(), (self.rows, first, "unavailable_cached"))
        self.now += INTERVAL + 120
        self.assertEqual(self.update()[2], "cached")
        self.assertEqual(self.request.call_count, 4)

    def test_invalid_payload_not_cached(self):
        self.request.side_effect = [self.marker, [{"group": {"groupOrderID": 7}}]]
        self.assertEqual(self.update(), ([], None, "unavailable"))

    def test_hosted_and_default_paths_do_not_request_network(self):
        with tempfile.TemporaryDirectory() as path, patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), \
                patch("ff_secondary.update") as network:
            root = Path(path)
            report = collect(root)
            self.assertTrue(all(r["status"] == "disabled_no_private_cache" for r in report))
            self.assertEqual((root / ".ff_transient/secondary.json").read_text(), "[]")
            with self.assertRaisesRegex(ValueError, "Hosted"):
                collect(root, cache=self.cache, contact=self.contact, matchday=8)
            network.assert_not_called()
