import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from ff_scientific import run

class ScientificTest(unittest.TestCase):
    def test_missing(self):
        with TemporaryDirectory() as d:
            result=run(Path(d))
            self.assertEqual(result["original_count"],0)
            self.assertEqual(result["matched_count"],0)
            self.assertIsNone(result["metrics"])
            self.assertFalse(result["ledger_present"])
