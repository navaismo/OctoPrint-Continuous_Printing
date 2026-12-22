import json
import unittest
from copy import deepcopy
from pathlib import Path

from octoprint_continuous_printing.core.parser import ValidationError
from octoprint_continuous_printing.layout import propose
from octoprint_continuous_printing.virtual_compiler import compile_virtual


class VirtualCompilerTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).parent / 'fixtures' / 'virtual'
        self.paths = [root / 'segment1.gcode', root / 'segment2.gcode']
        self.config = json.loads((root / 'config.json').read_text())

    def test_complete_synthetic_job_and_retraction(self):
        before = [p.read_bytes() for p in self.paths]
        job, report = compile_virtual(self.paths, self.config)
        text = job.decode()
        self.assertEqual([p.read_bytes() for p in self.paths], before)
        self.assertEqual(job, compile_virtual(self.paths, self.config)[0])
        self.assertEqual(text.count('@pause'), 3)
        self.assertEqual(text.count('\nG28\n'), 1)
        self.assertEqual(text.count('M104 S0'), 1)
        self.assertEqual([x['id'] for x in report['checkpoints']], ['insert_1', 'reposition_1', 'insert_2'])
        self.assertEqual(report['normalizations'][0]['reason'], 'matching retraction already present')
        self.assertIn('; OCP NORMALIZED EXISTING RETRACTION G1 E-1.9 F2400\nG1 F2400\nG92 E-1.9', text)
        self.assertEqual([int(x.split('P')[1]) for x in text.splitlines() if x.startswith('M73 P')], [0, 25, 50, 75, 100])
        self.assertNotIn('M73 P50 R1\n', '\n'.join(x for x in text.splitlines() if not x.startswith(';')))
        self.assertEqual(report['remaining_time'], 'UNAVAILABLE')
        self.assertFalse(report['live_print_approved'])

    def test_rejects_wrong_environment_scripts_and_collision(self):
        for updates in ({'environment': 'LIVE'}, {'pause_scripts_empty': False}, {'z_lift_mm': 251},
                        {'excluded_rectangles': [[180, 180, 200, 200]]}):
            config = deepcopy(self.config)
            config.update(updates)
            with self.subTest(updates=updates), self.assertRaises(ValidationError):
                compile_virtual(self.paths, config)

    def test_layout_anchors_and_exclusions(self):
        layout, svg = propose(self.paths, exclusions=[[0, 0, 20, 20]],
                              anchors={'exit_xy': [10, 15], 'entry_xy': [4, 5]})
        self.assertEqual(layout['anchor_alignment']['relative_xy_to_coincide'], [6, 10])
        self.assertIsNone(layout['anchor_alignment']['physical_transport_mm'])
        self.assertNotIn([10, 10], [x['start'] for x in layout['candidate_marks']])
        self.assertIn(b'<svg', svg)
        self.assertFalse(layout['live_print_approved'])

    def test_host_scripts_own_pause_motion(self):
        config = deepcopy(self.config)
        config.update(pause_motion_owner='host_scripts', pause_scripts_reviewed_for_virtual=True)
        job, report = compile_virtual(self.paths, config)
        text = job.decode()
        self.assertEqual(report['pause_motion_owner'], 'host_scripts')
        for checkpoint in report['checkpoints']:
            marker = '; OCP CHECKPOINT ' + checkpoint['id']
            before = text[:text.index(marker)]
            self.assertTrue(before.endswith('M400\nG92 E0\n'))
        self.assertEqual(text.count('G1 X10 Y210 F3000'), 0)
        self.assertTrue(all(c['source_pause_e'] == 0 for c in report['checkpoints']))
        config['pause_scripts_reviewed_for_virtual'] = False
        with self.assertRaises(ValidationError):
            compile_virtual(self.paths, config)

    def test_configured_travel_feedrates_are_used(self):
        config = deepcopy(self.config)
        config.update(xy_feedrate=2400, z_feedrate=480)
        job, _ = compile_virtual(self.paths, config)
        text = job.decode()
        self.assertIn('G1 X10 Y210 F2400', text)
        self.assertIn(' F480\n', text)
        config['z_feedrate'] = 0
        with self.assertRaises(ValidationError):
            compile_virtual(self.paths, config)


if __name__ == '__main__':
    unittest.main()
