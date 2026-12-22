"""Focused real-source checks; optional inputs stay outside the repository."""
import json
import os
from pathlib import Path
import unittest

from octoprint_continuous_printing.assembly_layout import assembly, propose_marks
from octoprint_continuous_printing.core.conditional import analyze_segment
from octoprint_continuous_printing.virtual_compiler import compile_virtual, disabled_pause_scripts

ROOT = Path(os.environ.get('OCP_REAL_GCODE_DIR', '/nonexistent/ocp-real-fixtures'))
CONFIG = Path(os.environ.get('OCP_REAL_CONFIG', '/nonexistent/ocp-real-config'))
PATHS = [ROOT / 'Part1.gcode', ROOT / 'Part2.gcode']


@unittest.skipUnless(CONFIG.is_file() and all(p.is_file() for p in PATHS), 'real fixture configuration not supplied')
class RealUnifiedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = json.loads(CONFIG.read_text())
        cls.config['derive_entry_travel'] = True
        cls.config['mark_travel_clearance_mm'] = 2.0
        cls.before = [p.read_bytes() for p in PATHS]
        cls.artifact, cls.report = compile_virtual(PATHS, cls.config)
        cls.text = cls.artifact.decode()

    def test_source_integrity_sequence_and_metadata(self):
        self.assertEqual([p.read_bytes() for p in PATHS], self.before)
        self.assertEqual(self.report['layers'], 22)
        self.assertAlmostEqual(self.report['max_object_z_mm'], 3.4)
        self.assertIn('; max_z_height: 3.40\n', self.text)
        self.assertNotIn('\n; max_z_height: 1.00\n', self.text)
        self.assertEqual(self.text.count('@pause'), 3)
        self.assertEqual(self.text.count('; OCP GLOBAL_LAYER '), 22)
        self.assertEqual(self.text.count('; OCP LOCAL_LAYER '), 22)
        self.assertEqual(sum(line.split(';',1)[0].strip() == 'G28' for line in self.text.splitlines()), 1)
        self.assertEqual(sum(line.startswith('M420 ') for line in self.text.splitlines()), 1)
        self.assertEqual([len(s['thumbnails']) for s in self.report['segments']], [2, 2])
        self.assertEqual([x['id'] for x in self.report['checkpoints']], ['insert_1','reposition_1','insert_2'])
        self.assertIn('M109 S245', self.text)
        self.assertIn('M109 S245', self.text[self.text.index('; OCP SEGMENT 2'):])
        self.assertEqual(sum(line.strip() == 'G17' for line in self.text.splitlines()), 20)
        self.assertEqual(sum(line.startswith('G3 ') and ' P1' in line for line in self.text.splitlines()), 20)
        self.assertEqual(len(self.report['normalizations']), 1)
        self.assertIn('; OCP NORMALIZED EXISTING RETRACTION G1 E-1.9 F2400', self.text)
        self.assertFalse(self.report['live_print_approved'])

    def test_mark_travels_restore_entry_and_use_clearance(self):
        marker = self.report['marker_travel']
        self.assertEqual(marker['end_state']['e_position'], marker['source_entry_e'])
        self.assertEqual(marker['end_state']['retract_mm'], marker['source_entry_retract_mm'])
        self.assertTrue(marker['end_state']['relative_e'])
        self.assertFalse(marker['physical_pressure_verified'])
        block = self.text.split('; OCP ALIGNMENT MARKS - VIRTUAL CONFIGURATION\n', 1)[1].split('; OCP SEGMENT 1', 1)[0]
        self.assertEqual(block.count('G1 Z%s F600' % format(marker['travel_z_mm'], '.10g')), len(self.config['marks']) + 1)
        self.assertGreaterEqual(block.count('G1 E-'), len(self.config['marks']))
        self.assertGreaterEqual(block.count('G1 E1.9 F2400'), len(self.config['marks']))

    def test_transition_is_elevated_and_shutdown_review_is_conditional(self):
        transition = self.report['checkpoints'][1]
        self.assertEqual(transition['post_resume_entry_xyz'][:2], [135.439, 187.479])
        self.assertGreater(transition['safe_z'], transition['source_pause_xyz'][2])
        block = self.text.split('; OCP CHECKPOINT reposition_1', 1)[1].split('; OCP SEGMENT 2', 1)[0]
        self.assertLess(block.index('G1 Z51 F600'), block.index('G1 X135.439 Y187.479 F3000'))
        self.assertLess(block.index('G1 X135.439 Y187.479 F3000'), block.index('G1 Z1 F600'))
        self.assertFalse(transition['entry_clearance_physically_verified'])
        review = self.report['shutdown_review']
        self.assertEqual(review['status'], 'PHYSICAL_CLEARANCE_UNRESOLVED')
        self.assertEqual(len(review['motions']), 1)
        self.assertTrue(review['motions'][-1]['crosses_provisional_fabric_x_band'])
        self.assertAlmostEqual(self.report['finalization']['additional_retract_mm'], 0)
        self.assertAlmostEqual(self.report['finalization']['lift_z_mm'], 53.4)
        final = self.text.split('; OCP CONTINUOUS FINALIZATION\n', 1)[1]
        self.assertNotIn('G1 X5 Y5', final)
        self.assertIn('G1 Z53.4 F600\nG1 X0 Y220 F3000', final)
        self.assertIn('; OCP ORIGINAL G1 X5 Y5', self.text)

    def test_disabled_script_guards_and_retraction_balance(self):
        pause, resume = disabled_pause_scripts(self.config)
        for text in (pause, resume):
            self.assertIn('{% if false %}', text)
            self.assertIn('@cancel', text)
            self.assertIn('pause_position.f is not none', text)
            self.assertIn('pause_position.z <= 200', text)
            self.assertNotIn('F900', text)
        self.assertIn('G1 E-0.8 F2400', pause)
        self.assertIn('G1 E0.8 F2400', resume)
        self.assertIn('G1 Z{{ pause_position.z }} F600', resume)
        self.assertLess(resume.index('G1 X{{'), resume.index('G1 Z{{'))
        self.assertIn('G92 E{{ pause_position.e }}\nM83', resume)

    def test_retained_body_lines_preserve_order(self):
        output = iter(self.text.splitlines())
        for i, path in enumerate(PATHS):
            segment = analyze_segment('s%d' % (i+1), path)
            for rec in segment['records']:
                if rec['phase'] != 'body' or not rec['command'] or rec['command'] == 'M73':
                    continue
                raw = rec['raw']
                if i == 1 and rec['line'] == self.report['normalizations'][0]['source_line']:
                    raw = '; OCP NORMALIZED EXISTING RETRACTION ' + raw
                self.assertTrue(any(line == raw for line in output), 'missing or reordered body line %d' % rec['line'])

    def test_assembly_displacement_and_mark_clearance(self):
        report, svg = assembly(PATHS, self.config)
        self.assertAlmostEqual(report['net_assembly_displacement_xy_mm'][0], 0)
        self.assertAlmostEqual(report['net_assembly_displacement_xy_mm'][1], -133.872)
        self.assertAlmostEqual(report['estimated_edge_gap_mm'], .54)
        self.assertIsNone(report['temporary_withdrawal_mm'])
        self.assertIn(b'Final assembly', svg)
        self.assertGreater(len(report['marks']), 1)
        self.assertEqual(propose_marks(PATHS, self.config), self.config['marks'])
        for mark in report['marks']:
            for rect in self.config['excluded_rectangles']:
                ax, ay = mark['start']; bx, by = mark['end']
                self.assertTrue(max(ax,bx) < rect[0] or min(ax,bx) > rect[2] or max(ay,by) < rect[1] or min(ay,by) > rect[3])

    def test_marks_are_automatically_generated(self):
        config = dict(self.config)
        del config['marks']
        artifact, _ = compile_virtual(PATHS, config)
        self.assertEqual(artifact, self.artifact)

    def test_real_dry_run_preserves_trajectories_and_offsets_pauses(self):
        from octoprint_continuous_printing.dry_run import compile_dry_run
        from test_dry_run import xy_trajectory
        config = dict(self.config, dry_run_z_offset_mm=10)
        dry, report = compile_dry_run(self.artifact, config)
        self.assertEqual(xy_trajectory(self.text), xy_trajectory(dry.decode()))
        for source, transformed in zip(self.report['checkpoints'], report['checkpoints']):
            self.assertEqual(list(source['source_pause_xyz'][:2]), transformed['source_pause_xyz'][:2])
            self.assertAlmostEqual(source['source_pause_xyz'][2]+10, transformed['source_pause_xyz'][2])
        self.assertIn('G1 Z63.4 F600\nG1 X0 Y220 F3000', dry.decode())
        self.assertEqual(sum(x.startswith('G3 ') and ' P1' in x for x in dry.decode().splitlines()), 20)
