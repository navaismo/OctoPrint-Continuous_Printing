import os
import unittest
from pathlib import Path
from octoprint_continuous_printing.ux import inspect_source, intersections, suggest_anchors

ROOT = Path(os.environ.get('OCP_REAL_GCODE_DIR', '/nonexistent'))


class UxGeometryTests(unittest.TestCase):
    def test_intersections_follow_deposited_paths(self):
        paths = [[0, 0, 10, 0], [10, 0, 10, 10], [10, 10, 0, 10]]
        self.assertEqual(sorted(intersections(paths, 'Y', 5)), [0, 10])
        previous = {'bounds': [[0, 10], [0, 10], [0, 1]], 'paths': paths}
        following = {'bounds': [[0, 10], [0, 10], [0, 1]], 'paths': paths}
        suggestion = suggest_anchors(previous, following, 'Y')
        self.assertEqual(suggestion['exit_xy'], [5, 10])
        self.assertEqual(suggestion['entry_xy'], [5, 0])

    @unittest.skipUnless((ROOT / 'Part1.gcode').is_file() and (ROOT / 'Part2.gcode').is_file(), 'real sources unavailable')
    def test_real_sources_have_metadata_and_contour_suggestions(self):
        first = inspect_source(ROOT / 'Part1.gcode')
        second = inspect_source(ROOT / 'Part2.gcode')
        self.assertEqual((first['layers'], second['layers']), (5, 17))
        self.assertTrue(first['thumbnail'])
        self.assertTrue(first['material'])
        self.assertGreater(first['duration_seconds'], 0)
        self.assertAlmostEqual(first['object_height_mm'], 1.0)
        proposal = suggest_anchors(first, second, 'Y')
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal['exit_xy'][0], proposal['entry_xy'][0])
        self.assertIn('NOT_PHYSICALLY_VERIFIED', proposal['status'])
