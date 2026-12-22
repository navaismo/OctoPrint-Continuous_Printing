"""Keep manual XY placement, references and offline candidate output consistent."""
import os
from pathlib import Path
import tempfile
import unittest

from octoprint_continuous_printing.core.conditional import analyze_segment
from octoprint_continuous_printing.core.parser import ValidationError
from octoprint_continuous_printing.geometry_workflow import plan
from octoprint_continuous_printing.ux import inspect_source, suggest_anchors
from octoprint_continuous_printing.workflow import compile_job

ROOT = Path(os.environ.get('OCP_REAL_GCODE_DIR', '/nonexistent'))
STARS = [ROOT / 'Star_p1_PETG_7m48s.gcode', ROOT / 'Star_p2_PETG_7m46s.gcode']


class AssemblyEditorTests(unittest.TestCase):
    def test_cached_analysis_is_content_keyed_and_isolated(self):
        source = Path(__file__).parent / 'fixtures' / 'virtual' / 'segment1.gcode'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'source.gcode'
            original = source.read_text()
            path.write_text(original)
            a = analyze_segment('first', path)
            a['records'][0]['raw'] = 'modified in caller'
            b = analyze_segment('second', path)
            self.assertEqual(b['id'], 'second')
            self.assertNotEqual(b['records'][0]['raw'], 'modified in caller')
            path.write_text(original.replace('G1 X20 E1 F600', 'G1 Xbroken E1 F600'))
            with self.assertRaises(ValidationError):
                analyze_segment('second', path)

    @unittest.skipUnless(all(p.is_file() for p in STARS), 'optional Star sources unavailable')
    def test_lateral_translation_updates_marks_and_compiled_candidate(self):
        before = [p.read_bytes() for p in STARS]
        left, right = [inspect_source(p) for p in STARS]
        self.assertEqual([left['layers'], right['layers']], [4, 4])
        self.assertLess(len(left['paths']), 100)
        anchor = suggest_anchors(left, right, 'Y')
        transition = dict(anchor, gap_mm=1, gap_direction=-1, displacement_xy_mm=[2.0, 3.0])
        config = {'transport_axis': 'Y', 'fabric_width_mm': 130, 'fabric_center_mm': 110,
                  'plate_width_mm': 220, 'plate_depth_mm': 220, 'mark_margin_mm': 10,
                  'mark_length_mm': 5, 'transitions': [transition],
                  'limits': [[-13, 220], [-15, 227], [0, 250]], 'parking_xy': [0, 220],
                  'z_lift_mm': 50, 'pause_scripts_reviewed': False, 'dry_run_z_offset_mm': 10}
        layout = plan(STARS, config)
        self.assertEqual(layout['displacements'], [[2.0, 3.0]])
        initial = [m for m in layout['marks'] if m['role'] == 'initial_alignment']
        final = [m for m in layout['marks'] if m['role'] == 'final_seam']
        self.assertEqual(len(initial), len(final))
        for a, b in zip(initial, final):
            self.assertAlmostEqual(a['start'][0] + 2, b['start'][0])
            self.assertAlmostEqual(a['start'][1] + 3, b['start'][1])
        result = compile_job(STARS, ['a.gcode', 'b.gcode'], config, True)
        self.assertEqual(result['geometry']['transitions'][0]['displacement_xy_mm'], [2.0, 3.0])
        self.assertIn(b'; OCP FABRIC_TRANSITION 1 ', result['job'])
        self.assertIn(b'"displacement_xy_mm":[2.0,3.0]', result['job'])
        self.assertEqual(result['job'].count(b'@pause'), 3)
        self.assertEqual(result['dry_run'].count(b'@pause'), 3)
        self.assertFalse(result['report']['live_print_approved'])
        self.assertTrue(any('not reviewed' in x for x in result['report']['unresolved']))
        self.assertEqual(before, [p.read_bytes() for p in STARS])
