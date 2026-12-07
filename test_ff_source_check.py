import json
import unittest
from urllib.error import HTTPError
from ff_source_check import check


class SourceCheckTest(unittest.TestCase):
    def test_only_allowlisted_codes_and_no_payload(self):
        def fetch(url, token):
            self.assertTrue(url.endswith("/competitions"))
            return json.dumps({"competitions": [{"code": "SA", "secret": "not logged"},
                                                {"code": "XX"}, {"code": "PL"}]}).encode()
        result = check("synthetic-token", fetch)
        self.assertEqual(result["listed_target_codes"], ["PL", "SA"])
        self.assertNotIn("secret", json.dumps(result))
        self.assertFalse(result["match_endpoint_access_verified"])

    def test_missing_token_never_contacts_source(self):
        for token in (None, "", "with space"):
            self.assertEqual(check(token, lambda *a: self.fail("unexpected network"))["status"],
                             "credential_missing_or_invalid")

    def test_http_error_is_sanitized(self):
        def fetch(*args):
            raise HTTPError("https://example.invalid", 403, "private detail", {}, None)
        self.assertEqual(check("synthetic-token", fetch), {"status": "http_error", "code": 403})
