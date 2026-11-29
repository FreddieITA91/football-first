import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ff_private_runner as runner

@unittest.skipUnless(os.name == "posix", "POSIX runner")
class PrivateRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "inputs").mkdir(mode=0o700)
        self.env = patch.dict(os.environ, {"GITHUB_ACTIONS": "false"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_real_empty_inputs_remain_blocked(self):
        result = runner.run(self.root)
        self.assertEqual(result["added"], 0)
        self.assertEqual(result["status"], "awaiting_independent_source_approval")
        self.assertIsNotNone(runner.current(self.root))

    def test_failure_preserves_current(self):
        runner.run(self.root)
        previous = runner.current(self.root)
        with patch.object(runner, "cohort_run", side_effect=RuntimeError("synthetic failure")):
            with self.assertRaises(RuntimeError):
                runner.run(self.root)
        self.assertEqual(runner.current(self.root), previous)

    def test_snapshot_tamper_blocks(self):
        runner.run(self.root)
        p = runner.current(self.root) / "reports/cohort.json"
        p.write_text("{}")
        with self.assertRaises(ValueError):
            runner.run(self.root)

    def test_second_run_preserves_previous_generation(self):
        runner.run(self.root)
        previous = runner.current(self.root)
        runner.run(self.root)
        self.assertNotEqual(runner.current(self.root), previous)
        self.assertTrue(previous.is_dir())

    def test_hosted_and_world_readable_blocked(self):
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            with self.assertRaises(ValueError):
                runner.run(self.root)
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            runner.run(self.root)
        self.root.chmod(0o700)

    def test_symlink_input_rejected(self):
        (self.root / "inputs/source_approvals.json").symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            runner.run(self.root)

    def test_missing_pointer_does_not_reset(self):
        runner.run(self.root)
        (self.root / "CURRENT").unlink()
        with self.assertRaises(ValueError):
            runner.run(self.root)

    def test_reviewed_outcome_cannot_be_removed(self):
        p = self.root / "inputs/verified_outcomes.json"
        p.write_text(json.dumps([{"id": "synthetic"}]))
        p.chmod(0o600)
        with patch.object(runner, "cohort_run", return_value={"added": 0}):
            runner.run(self.root)
            p.write_text("[]")
            with self.assertRaises(ValueError):
                runner.run(self.root)

if __name__ == "__main__":
    unittest.main()
