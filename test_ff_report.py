import tempfile
import unittest
import json
from pathlib import Path
from ff_report import run

class ReportTest(unittest.TestCase):
    def test_empty_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            report=run(root)
            self.assertEqual(report["verified_count"],0)
            self.assertEqual(report["market"]["n"],0)
            self.assertEqual(json.loads((root/"reports/latest.json").read_text()),report)
