import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from xml.etree import ElementTree
from ff_metrics import evaluate
from ff_reliability import export,render

class ReliabilityTest(unittest.TestCase):
    def test_svg(self):
        m=evaluate([dict(id="a",probability=.7,outcome=1)])
        self.assertTrue(ElementTree.fromstring(render(m)).tag.endswith("svg"))
    def test_no_interim_holdout(self):
        with TemporaryDirectory() as d:
            self.assertEqual(export({"holdout":{"verified":99,"status":"collecting_holdout"}},d),[])
            self.assertEqual(list(Path(d).iterdir()),[])
