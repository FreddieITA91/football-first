import unittest
from ff_model import probabilities

class ModelTest(unittest.TestCase):
    def test_reference(self):
        p=probabilities(1.5,1.5,1.2,1.2)
        self.assertAlmostEqual(p["lambda_home"],1.5)
        self.assertAlmostEqual(p["lambda_away"],1.2)
        self.assertAlmostEqual(p["total_ge_3"],0.506375508926538)
        self.assertAlmostEqual(p["home"]+p["draw"]+p["away"],1)
    def test_invalid(self):
        with self.assertRaises(ValueError):
            probabilities(-1,1,1,1)
    def test_symmetry(self):
        p=probabilities(1,1,1.1285714285714286,1.1285714285714286)
        self.assertAlmostEqual(p["home"],p["away"])
if __name__=="__main__":
    unittest.main()
