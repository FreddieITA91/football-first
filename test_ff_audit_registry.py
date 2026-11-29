import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from ff_audit_registry import append_run

class AuditRegistryTest(unittest.TestCase):
    def test_integrity(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"runs.jsonl"
            self.assertTrue(append_run(p,"1:1",{"report":{"n":1}}))
            self.assertFalse(append_run(p,"1:1",{"report":{"n":1}}))
            self.assertTrue(append_run(p,"2:1",{"report":{"n":2}}))
            self.assertEqual(len(p.read_text().splitlines()),2)
            p.write_text(p.read_text().replace("1:1","9:1"))
            with self.assertRaises(ValueError):
                append_run(p,"3:1",{})

    def test_conflicting_duplicate(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"runs.jsonl"
            append_run(p,"1:1",{"report":{"n":1}})
            before=p.read_bytes()
            with self.assertRaises(ValueError):
                append_run(p,"1:1",{"report":{"n":2}})
            self.assertEqual(p.read_bytes(),before)
