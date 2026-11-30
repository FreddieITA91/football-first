import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ff_operations import preflight, export_backup, verify_backup
from ff_private_runner import inventory

@unittest.skipUnless(os.name == "posix", "POSIX only")
class OperationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / "live"
        self.root.mkdir(mode=0o700)
        (self.root / "inputs").mkdir(mode=0o700)
        self.backup = base / "backup"
        self.backup.mkdir(mode=0o700)
        env = patch.dict(os.environ, {"GITHUB_ACTIONS": "false"})
        env.start()
        self.addCleanup(env.stop)

    def snapshot(self):
        gen = self.root / ("generation-" + "a" * 32)
        gen.mkdir(mode=0o700)
        (gen / "data").mkdir(mode=0o700)
        (gen / "manifest.json").write_text(json.dumps(inventory(gen), sort_keys=True))
        (gen / "manifest.json").chmod(0o600)
        (self.root / "CURRENT").write_text(gen.name + "\n")
        return gen

    def test_empty_state_is_blocked_without_enrollment(self):
        result = preflight(self.root)
        self.assertFalse(result["local_checks_passed"])
        self.assertIn("independent_source_approval_missing", result["blockers"])
        self.assertFalse(result["external_controls_verified"])
        self.assertFalse((self.root / "CURRENT").exists())

    def test_symlink_input_rejected(self):
        p = self.root / "inputs/source_approvals.json"
        p.symlink_to(self.backup / "missing")
        with self.assertRaises(ValueError):
            preflight(self.root)

    def test_backup_integrity_and_tamper(self):
        gen = self.snapshot()
        result = export_backup(self.root, self.backup)
        self.assertTrue(result["verified"])
        self.assertFalse(result["activated"])
        self.assertFalse(result["external_timestamp_verified"])
        self.assertTrue(verify_backup(self.backup, result["manifest_sha256"])["verified"])
        with self.assertRaises(ValueError):
            verify_backup(self.backup, "0" * 64)
        (self.backup / gen.name / "data/unexpected").write_text("tampered")
        with self.assertRaises(ValueError):
            verify_backup(self.backup, result["manifest_sha256"])

    def test_no_generation_no_backup(self):
        with self.assertRaises(ValueError):
            export_backup(self.root, self.backup)
        self.assertFalse(any(self.backup.iterdir()))

    def test_hosted_operations_refused(self):
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            with self.assertRaises(ValueError):
                preflight(self.root)

    def test_invalid_manifest_fails_closed(self):
        gen = self.snapshot()
        (gen / "data/extra").write_text("unexpected")
        with self.assertRaises(ValueError):
            preflight(self.root)
        with self.assertRaises(ValueError):
            export_backup(self.root, self.backup)

if __name__ == "__main__":
    unittest.main()
