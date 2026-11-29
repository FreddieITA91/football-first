import unittest,json
from tempfile import TemporaryDirectory
from pathlib import Path
from datetime import datetime,timezone
from ff_cohort import advance
class CohortTest(unittest.TestCase):
    def test_blocked_without_sources(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            (root/"data").mkdir()
            (root/"data"/"cohort_authorization.json").write_text(json.dumps({"cohort":"FF-P0-C1","authorized":True}))
            result=advance(root,[],[],[],datetime.now(timezone.utc),[])
            self.assertEqual(result["added"],0)
            self.assertFalse((root/"data"/"original_observations.jsonl").exists())
    def test_unauthorized(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            (root/"data").mkdir()
            (root/"data"/"cohort_authorization.json").write_text("{}")
            with self.assertRaises(ValueError):
                advance(root,[],[],[],datetime.now(timezone.utc),[])
