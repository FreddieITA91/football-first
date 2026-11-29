import unittest
from ff_identity import resolver
class IdentityTest(unittest.TestCase):
    def test_scope(self):
        r=resolver([dict(competition="a",alias="Club A",canonical="A",evidence_ref="synthetic")])
        self.assertEqual(r("a","Club A"),"a")
        self.assertEqual(r("b","Club A"),"cluba")
    def test_conflict(self):
        a=dict(competition="a",alias="Club A",canonical="A",evidence_ref="synthetic")
        with self.assertRaises(ValueError):
            resolver([a,dict(a,canonical="B")])
