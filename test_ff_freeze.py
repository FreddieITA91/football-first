import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from ff_freeze import freeze

class FreezeTest(unittest.TestCase):
    def test_freeze(self):
        rows=[dict(id=str(i),kickoff="2026-01-01T12:00:00+00:00",probability=0.4,outcome=i%2,status="FINISHED",outcome_verified=True,original_hash=str(i)) for i in range(100)]
        with TemporaryDirectory() as d:
            p=Path(d)/"freeze.json"
            first=freeze(p,rows)
            self.assertEqual(first,freeze(p,rows))
            with self.assertRaises(ValueError):
                freeze(p,[dict(r,outcome=1-r["outcome"]) for r in rows])
            p.write_text(p.read_text().replace("FF-P0","FF-P1"))
            with self.assertRaises(ValueError):
                freeze(p,rows)
