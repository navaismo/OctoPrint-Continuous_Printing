import json
import unittest
from pathlib import Path

from octoprint_continuous_printing.core.parser import ValidationError, parse
from octoprint_continuous_printing.dry_run import compile_dry_run, disabled_dry_run_scripts
from octoprint_continuous_printing.virtual_compiler import compile_virtual


def xy_trajectory(text):
    mode = None
    result = []
    for raw in text.splitlines():
        if not raw.strip() or raw.strip().startswith('@'):
            continue
        line = parse(raw)[0]
        if line.command in ('G90','G91'):
            mode = line.command
        if line.command in ('G0','G1','G2','G3') and ({'X','Y','I','J'} & set(line.params)):
            result.append((mode, line.command, tuple((k,v) for k,v in line.params.items() if k in 'XYIJP')))
    return result


class DryRunTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).parent / 'fixtures' / 'virtual'
        self.config = json.loads((root/'config.json').read_text())
        self.config['dry_run_z_offset_mm'] = 10
        self.job, self.source_report = compile_virtual([root/'segment1.gcode', root/'segment2.gcode'], self.config)

    def test_motion_only_preserves_xy_and_elevates_checkpoints(self):
        dry, report = compile_dry_run(self.job, self.config)
        self.assertEqual(xy_trajectory(self.job.decode()), xy_trajectory(dry.decode()))
        self.assertEqual([c['id'] for c in report['checkpoints']], ['insert_1','reposition_1','insert_2'])
        self.assertEqual(dry.decode().count('@pause'), 3)
        for before, after in zip(self.source_report['checkpoints'], report['checkpoints']):
            source = before.get('source_pause_xyz')
            if source is not None:
                self.assertEqual(after['source_pause_xyz'][:2], list(source[:2]))
                self.assertAlmostEqual(after['source_pause_xyz'][2], source[2] + 10)
        for raw in dry.decode().splitlines():
            if not raw.strip() or raw.strip().startswith('@'):
                continue
            line = parse(raw)[0]
            self.assertNotIn(line.command, ('M82','M83','M104','M109','M140','M190','M221','G92'))
            if line.command in ('G0','G1','G2','G3'):
                self.assertNotIn('E', line.params)
            if line.command in ('M201','M203','M205'):
                self.assertNotIn('E', line.params)
            if line.command == 'M204':
                self.assertNotIn('R', line.params)
        self.assertFalse(report['live_print_approved'])

    def test_relative_z_is_not_offset_twice_and_limit_is_checked(self):
        altered = self.job.decode().replace('G1 Z0.4 F1200', 'G91\nG1 Z0.2 F1200\nG90', 1)
        dry, _ = compile_dry_run(altered, self.config)
        self.assertIn('G91\nG1 Z0.2 F1200\nG90', dry.decode())
        bad = dict(self.config, dry_run_z_offset_mm=249)
        with self.assertRaises(ValidationError):
            compile_dry_run(self.job, bad)

    def test_disabled_dry_scripts_never_generate_e_or_heaters(self):
        pause, resume = disabled_dry_run_scripts(self.config)
        for script in (pause,resume):
            self.assertIn('{% if false %}', script)
            self.assertIn('@cancel', script)
            self.assertNotIn('M83', script)
            self.assertNotIn('G92 E', script)
            self.assertNotIn('G1 E', script)
            self.assertNotIn('M104', script)
        self.assertLess(resume.index('G1 X{{'),resume.index('G1 Z{{'))
