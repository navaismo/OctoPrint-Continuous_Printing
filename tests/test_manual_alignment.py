"""Regression tests for the manual alignment manufacturing workflow."""
import os
import unittest
from pathlib import Path

from octoprint_continuous_printing.workflow import compile_job
from octoprint_continuous_printing.integrity import verify
import io


class ManualAlignmentTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).parent / 'fixtures' / 'virtual'
        self.paths = [root / 'segment1.gcode', root / 'segment2.gcode']
        self.config = {'manual_alignment': True, 'limits': [[0, 220], [0, 220], [0, 250]],
                       'parking_xy': [0, 220], 'z_lift_mm': 50}

    def compile(self, paths):
        return compile_job(paths, [p.name for p in paths], self.config, True)

    def test_release_headers_and_source_names(self):
        result = self.compile(self.paths)
        self.assertTrue(result['job'].startswith(b'; OctoPrint Continuous Printing v0.1.0a2'))
        self.assertTrue(result['dry_run'].startswith(b'; DRY RUN - NO EXTRUSION OR HEATING'))
        self.assertIn(b'OCP SOURCE_NAME 1 "segment1.gcode"', result['job'])
        self.assertIn(b'OCP SOURCE_NAME 2 "segment2.gcode"', result['job'])
        self.assertNotIn(b'NOT APPROVED FOR PHYSICAL PRINTING', result['job'])

    def test_four_segments_keep_original_coordinates_and_bed_target(self):
        paths = [self.paths[0]] + [self.paths[1]] * 3
        before = [p.read_bytes() for p in paths]
        result = self.compile(paths)
        text = result['job'].decode()
        executable = [line for line in text.splitlines() if not line.startswith(';')]
        self.assertEqual(executable.count('@pause'), 7)
        self.assertEqual(executable.count('G28'), 1)
        self.assertEqual(executable.count('M140 S0'), 1)
        self.assertGreater(executable.index('M140 S0'), max(i for i, x in enumerate(executable) if x == '@pause'))
        self.assertNotIn('OCP ALIGNMENT MARKS', text)
        self.assertEqual(executable.count('G1 X40 E1 F600'), 3)
        self.assertEqual([p.read_bytes() for p in paths], before)
        self.assertTrue(verify(result['job'], io.BytesIO(result['job']))[0])
        self.assertTrue(verify(result['dry_run'], io.BytesIO(result['dry_run']), dry_run=True)[0])
        self.assertEqual(result['job'], self.compile(paths)['job'])

    def test_checkpoint_order_and_instructions(self):
        result = self.compile(self.paths)
        checkpoints = result['report']['checkpoints']
        self.assertEqual([c['id'] for c in checkpoints], ['insert_1', 'reposition_1', 'insert_2'])
        self.assertIn('thermal stabilization', checkpoints[1]['action'])
        self.assertIn(b'M117 Insert and tension fabric', result['job'])
        self.assertIn(b'M117 Remove assembly, replace PEI', result['job'])
        self.assertIn(b'M117 Align assembly, tension fabric', result['job'])
        self.assertIn('first layer', checkpoints[2]['action'])
        self.assertNotIn('seam', checkpoints[2]['action'].lower())

    @unittest.skipUnless(os.environ.get('OCP_REAL_GCODE_DIR'), 'real G-code directory not configured')
    def test_real_stars_without_alignment_configuration(self):
        root = Path(os.environ['OCP_REAL_GCODE_DIR'])
        paths = sorted(root.glob('Star_p*.gcode'))
        if len(paths) != 2:
            self.skipTest('Star files unavailable')
        self.config.update(limits=[[-13, 220], [-15, 227], [0, 250]], home_xyz=[0, 0, 0])
        result = self.compile(paths)
        self.assertEqual(result['report']['layers'], 8)
        self.assertEqual(len(result['report']['checkpoints']), 3)
        self.assertNotIn(b'OCP ALIGNMENT MARKS', result['job'])
        self.assertTrue(verify(result['dry_run'], io.BytesIO(result['dry_run']), dry_run=True)[0])
