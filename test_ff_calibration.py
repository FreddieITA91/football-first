import unittest
from ff_calibration import fit, apply

class CalibrationTest(unittest.TestCase):
    def test_balanced(self):
        rows=[dict(id=str(i),probability=.5,outcome=i%2) for i in range(100)]
        frozen=fit(rows)
        self.assertAlmostEqual(apply(.5,frozen),.5)
        self.assertEqual(frozen["n"],100)
    def test_sample_size(self):
        with self.assertRaises(ValueError):
            fit([])
    def test_duplicates(self):
        with self.assertRaises(ValueError):
            fit([dict(id="same",probability=.5,outcome=1)]*100)
