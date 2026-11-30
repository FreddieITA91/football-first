import json
from datetime import datetime, timedelta, timezone
import os
import unittest

import test_ff_timestamp_exchange as exchange
from ff_timestamp_exchange import make_query, verify_exchange
from ff_timestamp_verify import audit, sha


@unittest.skipUnless(os.name == "posix", "POSIX only")
class RevocationReviewTest(unittest.TestCase):
    setUp = exchange.ExchangeTest.setUp
    snapshot = exchange.ExchangeTest.snapshot
    setUpClass = classmethod(exchange.ExchangeTest.setUpClass.__func__)
    command = classmethod(exchange.ExchangeTest.command.__func__)
    write = exchange.ExchangeTest.write
    json_write = exchange.ExchangeTest.json_write
    sign = exchange.ExchangeTest.sign
    prepare = exchange.ExchangeTest.prepare

    def crl(self, revoked=False, wrong=False):
        (self.keydir / "index.txt").write_text("")
        issuer = "wrong" if wrong else "ca"
        (self.keydir / "crl.cnf").write_text(
            "[ca]\ndefault_ca=issuer\n[issuer]\ndatabase=index.txt\n"
            "certificate=" + issuer + ".pem\nprivate_key=" + issuer + ".key\n"
            "default_md=sha256\ndefault_crl_days=1\n")
        if revoked:
            self.command("ca", "-config", "crl.cnf", "-revoke", "tsa.pem", "-batch")
        self.command("ca", "-config", "crl.cnf", "-gencrl", "-out", "test.crl")
        return (self.keydir / "test.crl").read_bytes()

    def evidence(self):
        gen = self.prepare()
        query = make_query(self.h, self.policy["policy_oid"])
        token = self.sign(query)
        issued = verify_exchange(query, token, self.trust, self.h, self.policy["policy_oid"])
        self.now = issued + timedelta(seconds=30)
        self.write(self.h + ".tsq", query)
        self.write(self.h + ".tsr", token)
        self.row = dict(cohort="FF-P0-C1", authority="synthetic", reviewer_id="reviewer",
                        review_ref="receipt", commitment=self.h, query_sha256=sha(query),
                        receipt_sha256=sha(token), timestamp_at=issued.isoformat(),
                        reviewed_at=(issued + timedelta(seconds=1)).isoformat())
        self.json_write("receipts.json", [self.row])
        self.install_crl(self.crl())
        return gen

    def install_crl(self, crl):
        self.write("crls.pem", crl)
        self.policy["crls_sha256"] = sha(crl)
        self.json_write("policy.json", self.policy)
        self.review = dict(cohort="FF-P0-C1", authority="synthetic",
                           policy_sha256=sha((self.backup / "policy.json").read_bytes()),
                           crls_sha256=sha(crl), reviewer_id="reviewer", operator_id="operator",
                           reviewed_at=self.now.isoformat())
        for key in ("independence_ref", "certificate_identity_ref", "licensing_ref",
                    "clock_ref", "revocation_ref", "transport_ref", "retention_ref"):
            self.review[key] = "synthetic-" + key
        self.json_write("independent_review.json", self.review)

    def check(self, now=None):
        return audit(self.root, self.backup, now or self.now, require_exchange=True,
                     require_revocation=True, require_review=True)

    def test_valid_crl_and_review_read_only(self):
        from ff_private_runner import inventory
        gen = self.evidence()
        before = inventory(gen)
        result = self.check()
        self.assertTrue(result["revocation_checked"])
        self.assertTrue(result["review_declarations_checked"])
        for key in ("trust_independence_verified", "reviewer_identity_authenticated",
                    "external_timestamp_verified", "enrollment_authorized", "scientific_validation"):
            self.assertFalse(result[key])
        self.assertEqual(inventory(gen), before)

    def test_revoked_wrong_issuer_and_tampered(self):
        self.evidence()
        self.install_crl(self.crl(revoked=True))
        with self.assertRaises(ValueError):
            self.check()
        self.install_crl(self.crl(wrong=True))
        with self.assertRaises(ValueError):
            self.check()
        self.install_crl(self.crl())
        self.write("crls.pem", b"tampered")
        with self.assertRaises(ValueError):
            self.check()

    def test_expired_crl(self):
        self.evidence()
        with self.assertRaises(ValueError):
            self.check(self.now + timedelta(days=1, minutes=1))

    def test_review_binding_and_empty_coverage(self):
        self.evidence()
        self.review["operator_id"] = self.review["reviewer_id"]
        self.json_write("independent_review.json", self.review)
        with self.assertRaises(ValueError):
            self.check()
        self.review["operator_id"] = "operator"
        self.review["policy_sha256"] = "0" * 64
        self.json_write("independent_review.json", self.review)
        with self.assertRaises(ValueError):
            self.check()
        self.install_crl(self.crl())
        self.row["reviewer_id"] = "another"
        self.json_write("receipts.json", [self.row])
        with self.assertRaises(ValueError):
            self.check()
        self.json_write("receipts.json", [])
        result = self.check()
        self.assertFalse(result["revocation_checked"])
        self.assertFalse(result["review_declarations_checked"])

    def test_no_downgrade(self):
        self.evidence()
        with self.assertRaises(ValueError):
            audit(self.root, self.backup, self.now, require_review=True)
        with self.assertRaises(ValueError):
            audit(self.root, self.backup, self.now, require_revocation=True)


if __name__ == "__main__":
    unittest.main()
