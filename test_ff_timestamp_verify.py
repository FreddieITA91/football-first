import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ff_private_runner import inventory
from ff_registry import append
from ff_timestamp_verify import audit, signed_time, field
from test_ff_operations import OperationsTest as BaseOperations


OID = "1.2.3.4.5.6.7.8.9"


@unittest.skipUnless(os.name == "posix", "POSIX only")
class TimestampTest(unittest.TestCase):
    setUp = BaseOperations.setUp
    snapshot = BaseOperations.snapshot

    @classmethod
    def setUpClass(cls):
        cls.keys = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.keys.cleanup)
        cls.keydir = Path(cls.keys.name)
        cls.binary = shutil.which("openssl", path=os.defpath)
        if not cls.binary:
            raise RuntimeError("OpenSSL 3.x required for real cryptographic tests")
        for name in ("ca", "wrong"):
            cls.command("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                        "-subj", "/CN=Synthetic-" + name, "-keyout", name + ".key",
                        "-out", name + ".pem", "-addext", "basicConstraints=critical,CA:TRUE",
                        "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        cls.command("req", "-new", "-newkey", "rsa:2048", "-nodes",
                    "-subj", "/CN=SyntheticTSA", "-keyout", "tsa.key", "-out", "tsa.csr")
        (cls.keydir / "ext").write_text(
            "basicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature\n"
            "extendedKeyUsage=critical,timeStamping\n")
        cls.command("x509", "-req", "-in", "tsa.csr", "-CA", "ca.pem",
                    "-CAkey", "ca.key", "-CAcreateserial", "-out", "tsa.pem",
                    "-days", "2", "-extfile", "ext")
        (cls.keydir / "serial").write_text("01\n")
        (cls.keydir / "tsa.cnf").write_text(
            "[tsa]\ndefault_tsa=tsa_config\n[tsa_config]\n"
            "serial=serial\ncrypto_device=builtin\nsigner_cert=tsa.pem\n"
            "certs=ca.pem\nsigner_key=tsa.key\nsigner_digest=sha256\n"
            "default_policy=" + OID + "\nother_policies=1.2.3.4.5.6.7.8.10\n"
            "digests=sha256\naccuracy=secs:1\nordering=no\ntsa_name=yes\n"
            "ess_cert_id_chain=no\ness_cert_id_alg=sha256\n")

    @classmethod
    def command(cls, *args):
        return subprocess.run([cls.binary, *args], cwd=cls.keydir,
                              env={"PATH": os.defpath, "LC_ALL": "C", "TZ": "UTC",
                                   "OPENSSL_CONF": os.devnull},
                              capture_output=True, check=True, timeout=20).stdout

    def token(self, commitment):
        self.command("ts", "-query", "-digest", commitment, "-sha256", "-cert",
                     "-out", "query.tsq")
        self.command("ts", "-reply", "-config", "tsa.cnf", "-queryfile", "query.tsq",
                     "-out", "token.tsr")
        text = self.command("ts", "-reply", "-in", "token.tsr", "-text").decode("ascii")
        return (self.keydir / "token.tsr").read_bytes(), signed_time(field(text, "Time stamp"))

    def write(self, name, data):
        p = self.backup / name
        p.write_bytes(data)
        p.chmod(0o600)

    def json_write(self, name, data):
        self.write(name, json.dumps(data).encode())

    def prepare(self):
        gen = self.snapshot()
        now = datetime.now(timezone.utc)
        self.h = append(gen / "data/original_observations.jsonl",
                        {"id": "synthetic-only", "version": "FF-P0",
                         "prediction_at": (now - timedelta(minutes=5)).isoformat(),
                         "kickoff": (now + timedelta(minutes=5)).isoformat()})
        (gen / "manifest.json").write_text(json.dumps(inventory(gen), sort_keys=True))
        token, issued = self.token(self.h)
        trust = (self.keydir / "ca.pem").read_bytes()
        self.now = issued + timedelta(seconds=30)
        self.policy = {"cohort": "FF-P0-C1", "authority": "synthetic",
                       "review_ref": "synthetic", "approved_at": (now - timedelta(days=1)).isoformat(),
                       "policy_oid": OID, "clock_error_seconds": 2,
                       "roots_sha256": hashlib.sha256(trust).hexdigest()}
        self.row = {"cohort": "FF-P0-C1", "authority": "synthetic", "review_ref": "synthetic",
                    "commitment": self.h, "receipt_sha256": hashlib.sha256(token).hexdigest(),
                    "timestamp_at": issued.isoformat(),
                    "reviewed_at": (issued + timedelta(seconds=1)).isoformat()}
        self.write("roots.pem", trust)
        self.write(self.h + ".tsr", token)
        self.json_write("policy.json", self.policy)
        self.json_write("receipts.json", [self.row])
        return gen

    def check(self):
        return audit(self.root, self.backup, self.now)

    def test_real_signed_response_and_read_only(self):
        gen = self.prepare()
        before = inventory(gen)
        pointer = (self.root / "CURRENT").read_bytes()
        result = self.check()
        self.assertTrue(result["all_tokens_cryptographically_verified"])
        self.assertEqual(result["coverage"]["calibration"]["cryptographically_verified"], 1)
        for key in ("trust_independence_verified", "revocation_checked",
                    "external_timestamp_verified", "enrollment_authorized", "scientific_validation"):
            self.assertFalse(result[key])
        self.assertEqual(inventory(gen), before)
        self.assertEqual((self.root / "CURRENT").read_bytes(), pointer)

    def test_wrong_signed_imprint(self):
        self.prepare()
        token, issued = self.token("f" * 64)
        self.write(self.h + ".tsr", token)
        self.row.update(receipt_sha256=hashlib.sha256(token).hexdigest(),
                        timestamp_at=issued.isoformat())
        self.json_write("receipts.json", [self.row])
        with self.assertRaises(ValueError):
            self.check()

    def test_untrusted_root_even_if_digest_matches_policy(self):
        self.prepare()
        trust = (self.keydir / "wrong.pem").read_bytes()
        self.write("roots.pem", trust)
        self.policy["roots_sha256"] = hashlib.sha256(trust).hexdigest()
        self.json_write("policy.json", self.policy)
        with self.assertRaises(ValueError):
            self.check()

    def test_wrong_declared_time_and_late_approval(self):
        self.prepare()
        original = dict(self.row)
        self.row["timestamp_at"] = self.now.isoformat()
        self.json_write("receipts.json", [self.row])
        with self.assertRaises(ValueError):
            self.check()
        self.json_write("receipts.json", [original])
        self.policy["approved_at"] = original["timestamp_at"]
        self.json_write("policy.json", self.policy)
        with self.assertRaises(ValueError):
            self.check()

    def test_missing_duplicate_and_bad_policy(self):
        self.prepare()
        self.json_write("receipts.json", [])
        result = self.check()
        self.assertFalse(result["all_tokens_cryptographically_verified"])
        self.assertEqual(result["coverage"]["calibration"]["missing_tokens"], 1)
        self.json_write("receipts.json", [self.row, self.row])
        with self.assertRaises(ValueError):
            self.check()
        self.json_write("receipts.json", [self.row])
        self.policy["policy_oid"] = "1.2.3.4.5.6.7.8.10"
        self.json_write("policy.json", self.policy)
        with self.assertRaises(ValueError):
            self.check()

    def test_changed_token_insecure_files_and_hosted(self):
        self.prepare()
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            with self.assertRaises(ValueError):
                self.check()
        p = self.backup / (self.h + ".tsr")
        p.chmod(0o644)
        with self.assertRaises(ValueError):
            self.check()
        self.write(p.name, b"tampered")
        with self.assertRaises(ValueError):
            self.check()
        # Even updating the declared digest cannot turn malformed bytes into a token.
        self.row["receipt_sha256"] = hashlib.sha256(b"tampered").hexdigest()
        self.json_write("receipts.json", [self.row])
        with self.assertRaises(ValueError):
            self.check()


if __name__ == "__main__":
    unittest.main()
