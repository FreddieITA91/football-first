import unittest
from ff_phase import assess

class PhaseTest(unittest.TestCase):
    def test_calibration(self):
        self.assertEqual(assess(0,0,{}, {})["phase"],"awaiting_original_registry")
        self.assertEqual(assess(100,99,{}, {})["phase"],"awaiting_calibration_outcomes")
        self.assertEqual(assess(100,100,{}, {})["phase"],"awaiting_freeze")
    def test_authorized_fresh_cohort(self):
        result=assess(0,0,{}, {},fresh_cohort_authorized=True)
        self.assertEqual(result["phase"],"awaiting_first_prospective_record")
        self.assertFalse(result["new_enrollment_allowed"])
    def test_holdout(self):
        self.assertEqual(assess(100,100,{"freeze_hash":"x"}, {})["phase"],"holdout")
        self.assertEqual(assess(100,100,{"recorded":100,"verified":99}, {})["phase"],"awaiting_holdout_outcomes")
        result=assess(100,100,{"recorded":100,"verified":100,"status":"complete_pending_external_audit"}, {})
        self.assertTrue(result["collection_complete"])
        self.assertFalse(result["new_enrollment_allowed"])
    def test_invalid(self):
        for args in [(101,100,{}),(99,99,{"recorded":1}),(100,100,{"recorded":1,"verified":2})]:
            with self.assertRaises(ValueError):
                assess(*args,{})
