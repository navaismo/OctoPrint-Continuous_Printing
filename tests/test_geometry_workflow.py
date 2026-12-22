import os
import unittest
from copy import deepcopy
from pathlib import Path

from octoprint_continuous_printing.workflow import compile_job, preview

ROOT = Path(os.environ.get('OCP_REAL_GCODE_DIR', '/nonexistent'))
PATHS = [ROOT/'Part1.gcode', ROOT/'Part2.gcode']


@unittest.skipUnless(all(p.is_file() for p in PATHS), 'real sources unavailable')
class GeometryWorkflowTests(unittest.TestCase):
    def test_anchor_and_clearance_change_marks_and_displacement(self):
        config = {'transport_axis':'Y', 'fabric_width_mm':130, 'fabric_center_mm':110,
                  'plate_width_mm':220, 'plate_depth_mm':220, 'mark_margin_mm':10, 'mark_length_mm':5,
                  'transitions':[{'exit_xy':[110,164.934], 'entry_xy':[110,32.062], 'gap_mm':1}],
                  'limits':[[-13,220],[-15,227],[0,250]], 'parking_xy':[0,220], 'z_lift_mm':50,
                  'pause_scripts_reviewed':True, 'dry_run_z_offset_mm':10}
        first = compile_job(PATHS, ['a.gcode', 'b.gcode'], config, True)
        changed = deepcopy(config)
        changed['transitions'][0]['exit_xy'][1] -= 2
        changed['transitions'][0]['gap_mm'] += 1
        second = compile_job(PATHS, ['a.gcode', 'b.gcode'], changed)
        self.assertNotEqual(first['report']['assembly']['marks'], second['report']['assembly']['marks'])
        self.assertNotEqual(first['geometry']['transitions'], second['geometry']['transitions'])
        self.assertNotEqual(first['job'], second['job'])
        self.assertEqual(first['geometry']['candidate_marks'], first['report']['assembly']['marks'])
        self.assertEqual(first['report']['layers'], 22)
        self.assertFalse(first['report']['live_print_approved'])
        self.assertEqual(len(first['dry_run_report']['checkpoints']), 3)
        self.assertEqual(first['geometry']['candidate_marks'], first['report']['assembly']['marks'])
        flow = deepcopy(config)
        flow['mark_flow_multiplier'] = 1.1
        flowed, _ = preview(PATHS, flow)
        self.assertAlmostEqual(flowed['candidate_marks'][0]['extrusion_mm'],
                               first['geometry']['candidate_marks'][0]['extrusion_mm'] * 1.1)

    def test_three_segments_have_two_explicit_transitions(self):
        config = {'transport_axis':'Y', 'fabric_width_mm':130, 'fabric_center_mm':110,
                  'plate_width_mm':220, 'plate_depth_mm':220, 'mark_margin_mm':10, 'mark_length_mm':5,
                  'transitions':[{'exit_xy':[110,164.934], 'entry_xy':[110,32.062], 'gap_mm':1},
                                 {'exit_xy':[110,187.938], 'entry_xy':[110,32.062], 'gap_mm':1}],
                  'limits':[[-13,220],[-15,227],[0,250]], 'parking_xy':[0,220], 'z_lift_mm':50,
                  'pause_scripts_reviewed':True, 'dry_run_z_offset_mm':10}
        result = compile_job(PATHS + [PATHS[1]], ['a', 'b', 'c'], config, True)
        self.assertEqual(len(result['geometry']['transitions']), 2)
        self.assertEqual(len(result['report']['checkpoints']), 5)
        self.assertEqual(len(result['dry_run_report']['checkpoints']), 5)
