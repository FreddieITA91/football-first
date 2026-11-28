import tempfile
import unittest
from pathlib import Path
from ff_registry import append,read

class RegistryTest(unittest.TestCase):
    def test_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"ledger.jsonl"
            row=dict(id="synthetic",version="FF-P0",prediction_at="2026-01-01T10:00:00+00:00",kickoff="2026-01-01T12:00:00+00:00")
            append(p,row)
            self.assertEqual(read(p)[0]["body"],row)
            with self.assertRaises(ValueError):
                append(p,row)
            p.write_text(p.read_text().replace("synthetic","modified"))
            with self.assertRaises(ValueError):
                read(p)
    def test_late(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                append(Path(d)/"ledger",dict(id="x",version="FF-P0",prediction_at="2026-01-01T12:00:00+00:00",kickoff="2026-01-01T12:00:00+00:00"))
