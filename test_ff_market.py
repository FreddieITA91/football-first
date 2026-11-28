import unittest
from ff_market import normalize, benchmark
class MarketTest(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(normalize([1.9,1.9]),[.5,.5])
    def test_invalid(self):
        with self.assertRaises(ValueError):
            normalize([1,2])
    def test_empty(self):
        self.assertEqual(benchmark([])["n"],0)
    def test_unfinished(self):
        self.assertEqual(benchmark([{"status":"SCHEDULED"}])["n"],0)
