import hashlib
import json
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import Mock, patch

import test_ff_timestamp_verify as synthetic
from ff_timestamp_exchange import make_query, verify_exchange
from ff_timestamp_submit import endpoint, post, submit
from ff_timestamp_verify import audit, sha


@unittest.skipUnless(os.name == "posix", "POSIX only")
class ExchangeTest(unittest.TestCase):
    setUp = synthetic.TimestampTest.setUp
    snapshot = synthetic.TimestampTest.snapshot
    setUpClass = classmethod(synthetic.TimestampTest.setUpClass.__func__)
    command = classmethod(synthetic.TimestampTest.command.__func__)
    write = synthetic.TimestampTest.write
    json_write = synthetic.TimestampTest.json_write

    def sign(self, query):
        (self.keydir / "query.tsq").write_bytes(query)
        self.command("ts", "-reply", "-config", "tsa.cnf", "-queryfile",
                     "query.tsq", "-out", "token.tsr")
        return (self.keydir / "token.tsr").read_bytes()

    def prepare(self):
        gen = self.snapshot()
        from ff_registry import append
        from ff_private_runner import inventory
        now = datetime.now(timezone.utc)
        self.h = append(gen / "data/original_observations.jsonl",
                        {"id": "synthetic-only", "version": "FF-P0",
                         "prediction_at": (now - timedelta(minutes=5)).isoformat(),
                         "kickoff": (now + timedelta(minutes=5)).isoformat()})
        (gen / "manifest.json").write_text(json.dumps(inventory(gen), sort_keys=True))
        self.trust = (self.keydir / "ca.pem").read_bytes()
        self.policy = {"cohort": "FF-P0-C1", "authority": "synthetic",
                       "review_ref": "synthetic", "transport_review_ref": "synthetic",
                       "tsa_url": "https://tsa.example.invalid/timestamp",
                       "approved_at": (now - timedelta(days=1)).isoformat(),
                       "transport_approved_at": (now - timedelta(days=1)).isoformat(),
                       "policy_oid": synthetic.OID, "clock_error_seconds": 2,
                       "roots_sha256": hashlib.sha256(self.trust).hexdigest()}
        self.write("roots.pem", self.trust)
        self.json_write("policy.json", self.policy)
        return gen

    def test_real_query_response_nonce_and_imprint(self):
        digest = "1" * 64
        query = make_query(digest, synthetic.OID)
        token = self.sign(query)
        trust = (self.keydir / "ca.pem").read_bytes()
        self.assertIsNotNone(verify_exchange(query, token, trust, digest, synthetic.OID))
        different_nonce = make_query(digest, synthetic.OID)
        self.assertNotEqual(query, different_nonce)
        with self.assertRaises(ValueError):
            verify_exchange(different_nonce, token, trust, digest, synthetic.OID)
        with self.assertRaises(ValueError):
            verify_exchange(query, token, trust, "2" * 64, synthetic.OID)
        with self.assertRaises(ValueError):
            verify_exchange(query, token, trust, digest, "1.2.3.4.5.6.7.8.10")

    def test_openssl_oid_alias_does_not_change_the_signed_numeric_policy(self):
        from ff_timestamp_verify import field
        digest = "a" * 64
        known_oid = "1.3.6.1.5.5.7.2.1"
        config = self.keydir / "tsa.cnf"
        old = config.read_text()
        self.addCleanup(config.write_text, old)
        config.write_text(old.replace("other_policies=", "other_policies=" + known_oid + ","))
        query = make_query(digest, known_oid)
        token = self.sign(query)
        details = self.command("ts", "-reply", "-in", "token.tsr", "-text").decode("ascii")
        self.assertNotEqual(field(details, "Policy OID"), known_oid)
        trust = (self.keydir / "ca.pem").read_bytes()
        self.assertIsNotNone(verify_exchange(query, token, trust, digest, known_oid))
        with self.assertRaises(ValueError):
            verify_exchange(query, token, trust, digest, synthetic.OID)

    def test_submit_with_synthetic_transport_no_state_mutation(self):
        from ff_private_runner import inventory
        gen = self.prepare()
        before = inventory(gen)
        def transport(url, data):
            self.assertEqual(url, self.policy["tsa_url"])
            self.assertEqual((self.backup / (self.h + ".tsq")).read_bytes(), data)
            return self.sign(data)
        result = submit(self.root, self.backup, self.h, confirmed=True, transport=transport)
        self.assertTrue(result["query_response_verified"])
        self.assertTrue(result["review_pending"])
        self.assertFalse(result["enrollment_authorized"])
        self.assertFalse(result["external_timestamp_verified"])
        self.assertFalse(result["scientific_validation"])
        self.assertEqual(before, inventory(gen))
        self.assertEqual((self.backup / (self.h + ".tsq")).stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.backup / (self.h + ".tsr")).stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.backup / "receipts.json").exists())
        query = (self.backup / (self.h + ".tsq")).read_bytes()
        token = (self.backup / (self.h + ".tsr")).read_bytes()
        issued = verify_exchange(query, token, self.trust, self.h, synthetic.OID)
        reviewed = issued + timedelta(seconds=1)
        receipt = {"cohort": "FF-P0-C1", "authority": "synthetic",
                   "review_ref": "synthetic", "commitment": self.h,
                   "receipt_sha256": sha(token), "query_sha256": sha(query),
                   "timestamp_at": issued.isoformat(), "reviewed_at": reviewed.isoformat()}
        self.json_write("receipts.json", [receipt])
        report = audit(self.root, self.backup, reviewed, require_exchange=True)
        self.assertTrue(report["all_query_responses_verified"])
        receipt["query_sha256"] = "0" * 64
        self.json_write("receipts.json", [receipt])
        with self.assertRaises(ValueError):
            audit(self.root, self.backup, reviewed, require_exchange=True)
        with self.assertRaises(ValueError):
            submit(self.root, self.backup, self.h, confirmed=True, transport=transport)

    def test_confirmation_cutoff_and_interrupted_attempt(self):
        self.prepare()
        transport = Mock(side_effect=RuntimeError("synthetic transport failure"))
        with self.assertRaises(ValueError):
            submit(self.root, self.backup, self.h, transport=transport)
        with self.assertRaises(ValueError):
            submit(self.root, self.backup, self.h, confirmed=True, transport=transport,
                   clock=lambda: datetime.now(timezone.utc) + timedelta(hours=1))
        transport.assert_not_called()
        with self.assertRaises(RuntimeError):
            submit(self.root, self.backup, self.h, confirmed=True, transport=transport)
        self.assertTrue((self.backup / (self.h + ".tsq")).exists())
        with self.assertRaises(ValueError):
            submit(self.root, self.backup, self.h, confirmed=True, transport=transport)
        transport.assert_called_once()

    def test_endpoint_and_no_redirect(self):
        for url in ("http://tsa.example/x", "https://user@tsa.example/x",
                    "https://tsa.example:8443/x", "https://tsa.example/x?a=b",
                    "https://tsa.example/x#fragment"):
            with self.assertRaises(ValueError):
                endpoint(url)
        with patch("ff_timestamp_submit.http.client.HTTPSConnection") as factory:
            connection = factory.return_value
            connection.getresponse.return_value.status = 302
            with self.assertRaises(ValueError):
                post("https://tsa.example/x", b"synthetic")
            connection.request.assert_called_once()
            connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
