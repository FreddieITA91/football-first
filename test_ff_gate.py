"""Regression tests for the authorized fresh cohort; synthetic metadata only."""
import json
import tempfile
import unittest
from pathlib import Path
from ff_gate import assess, authorized


class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "data").mkdir()
        (self.root / "reports").mkdir()

    def put(self, path, value):
        (self.root / path).write_text(json.dumps(value))

    def test_new_cohort_not_blocked_by_legacy_market_or_no_results(self):
        self.put("data/cohort_authorization.json", dict(
            cohort="FF-P0-C1", authorized=True, model="FF-P0", legacy_count=5,
            legacy_status="unrecovered_excluded", calibration_target=100,
            holdout_target=100))
        self.put("reports/cohort.json", dict(approved_pairs=0, persistence_ready=False,
            persistence_status="hosted_persistence_not_configured"))
        report = assess(self.root)
        self.assertTrue(report["checks"]["new_cohort_authorized"])
        self.assertFalse(report["legacy_registry"]["recovery_required_for_c1"])
        self.assertFalse(report["market_archive_required_for_c1"])
        self.assertFalse(report["verified_outcomes_required_before_first_enrollment"])
        self.assertEqual(set(report["blockers"]), {"independent_sources_approved",
            "permanent_scientific_registry_validated", "private_execution_required"})
        self.assertFalse(report["official_enrollment_allowed"])

    def test_reports_never_authorize_public_enrollment(self):
        self.put("reports/cohort.json", dict(approved_pairs=2, persistence_ready=True))
        report = assess(self.root)
        self.assertTrue(report["checks"]["independent_sources_approved"])
        self.assertTrue(report["checks"]["permanent_scientific_registry_validated"])
        self.assertFalse(report["official_enrollment_allowed"])
        self.assertFalse(authorized(self.root))
