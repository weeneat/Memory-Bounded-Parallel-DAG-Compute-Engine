import unittest
from xml.etree import ElementTree

from dagrun.telemetry import timeline


class TimelineTest(unittest.TestCase):
    def test_empty_and_overlapping_attempts(self):
        self.assertIsNotNone(ElementTree.fromstring(timeline([])))
        rows = [(1, 2, 3, 42, 9, 10, {}, "killed"), (1, 2, 4, 43, 9.5, 10, {"records": 17}, "committed")]
        root = ElementTree.fromstring(timeline(rows[::-1]))
        bars = root.findall("{*}rect")[1:]
        self.assertEqual([float(b.get("width")) for b in bars], [560, 280])
        self.assertNotEqual(bars[0].get("fill"), bars[1].get("fill"))
        self.assertIn("17", root.itertext())
