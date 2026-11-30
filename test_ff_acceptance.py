"""Block N: integrated M acceptance with real synthetic timestamp and restore."""
import json
import os
import unittest
from unittest.mock import patch

from ff_acceptance import inspect, main
from ff_operations import export_backup
from ff_private_runner import inventory
import test_ff_timestamp_revocation as synthetic


@unittest.skipUnless(os.name == "posix", "POSIX only")
class AcceptanceTest(unittest.TestCase):
    setUp = synthetic.RevocationReviewTest.setUp
    snapshot = synthetic.RevocationReviewTest.snapshot
    setUpClass = classmethod(synthetic.RevocationReviewTest.setUpClass.__func__)
    command = classmethod(synthetic.RevocationReviewTest.command.__func__)
    write = synthetic.RevocationReviewTest.write
    json_write = synthetic.RevocationReviewTest.json_write
    sign = synthetic.RevocationReviewTest.sign
    prepare = synthetic.RevocationReviewTest.prepare
    crl = synthetic.RevocationReviewTest.crl
    evidence = synthetic.RevocationReviewTest.evidence
    install_crl = synthetic.RevocationReviewTest.install_crl

    def test_empty_and_cli_exit(self):
        report = inspect(self.root)
        self.assertIn("no_prospective_observations", report["local_blockers"])
        self.assertFalse(report["local_acceptance_checks_passed"])
        self.assertFalse((self.root / "CURRENT").exists())
        with patch("sys.argv", ["ff_acceptance", "--state", str(self.root),
                               "--require-local-complete"]), patch("builtins.print"):
            self.assertEqual(main(), 2)

    def test_combined_real_crypto_and_restore(self):
        gen = self.evidence()
        (gen / "data/original_observations.jsonl").chmod(0o600)
        backup = self.root.parent / "archive"
        scratch = self.root.parent / "scratch"
        backup.mkdir(mode=0o700)
        scratch.mkdir(mode=0o700)
        digest = export_backup(self.root, backup)["manifest_sha256"]
        before = inventory(gen)
        pointer = (self.root / "CURRENT").read_bytes()
        result = inspect(self.root, self.backup, backup, scratch, digest, self.now)
        self.assertEqual(result["calibration"], 1)
        self.assertTrue(result["strict_timestamp_checks_passed"])
        self.assertTrue(result["current_generation_restore_rehearsed"])
        self.assertFalse(result["local_preflight_passed"])
        self.assertFalse(result["local_acceptance_checks_passed"])
        for key in ("enrollment_authorized", "external_controls_verified",
                    "scientific_validation"):
            self.assertFalse(result[key])
        self.assertEqual(before, inventory(gen))
        self.assertEqual(before, inventory(backup / gen.name))
        self.assertEqual(pointer, (self.root / "CURRENT").read_bytes())
        self.assertFalse(any(scratch.iterdir()))
        self.assertNotIn(digest, json.dumps(result))
        self.assertNotIn(self.h, json.dumps(result))
        with self.assertRaises(ValueError):
            inspect(self.root, self.backup, backup, scratch, "0" * 64, self.now)
        self.json_write("receipts.json", [])
        result = inspect(self.root, self.backup, backup, scratch, digest, self.now)
        self.assertFalse(result["strict_timestamp_checks_passed"])
        self.install_crl(self.crl(revoked=True))
        self.json_write("receipts.json", [self.row])
        with self.assertRaises(ValueError):
            inspect(self.root, self.backup, backup, scratch, digest, self.now)

    def test_overlap_partial_and_hosted_refused(self):
        with self.assertRaises(ValueError):
            inspect(self.root, evidence=self.root)
        with self.assertRaises(ValueError):
            inspect(self.root, backup=self.backup)
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            with self.assertRaises(ValueError):
                inspect(self.root)


if __name__ == "__main__":
    unittest.main()
