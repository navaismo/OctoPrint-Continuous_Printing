"""Linear advance commands retain their meaning across segment boundaries."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from octoprint_continuous_printing.core.conditional import initial_state, observe, require_shape
from octoprint_continuous_printing.core.modal_state import State, apply
from octoprint_continuous_printing.core.models import MachineProfile
from octoprint_continuous_printing.core.parser import ValidationError, parse
from octoprint_continuous_printing.workflow import compile_job


class LinearAdvanceTests(unittest.TestCase):
    def setUp(self):
        self.profile = MachineProfile('test', (0, 0, 0), (220, 220, 250), 300, 120)
        self.root = Path(__file__).parent / 'fixtures' / 'virtual'
        self.config = {'manual_alignment': True, 'limits': [[0, 220], [0, 220], [0, 250]],
                       'parking_xy': [0, 220], 'z_lift_mm': 50}

    def test_supported_k_and_strict_validation(self):
        line = parse('M900 K0.082; Override pressure advance value')[0]
        state = State()
        require_shape(line, 'initialization')
        apply(state, line, self.profile, 'startup')
        self.assertEqual(state.linear_advance_k, 0.082)
        conditional = initial_state()
        observe(conditional, line, set())
        self.assertEqual(conditional['linear_advance_k']['value'], 0.082)
        for command in ('M900', 'M900 K-1', 'M900 K10.1', 'M900 T0 K0.1', 'M900 L1'):
            with self.subTest(command=command), self.assertRaises(ValidationError):
                require_shape(parse(command)[0], 'body')

    def test_per_segment_setting_restored_and_dry_run_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for index, k in enumerate((0.082, 0.13)):
                source = self.root / ('segment%d.gcode' % (index + 1))
                text = source.read_text().replace('G92 E0\nM104', 'G92 E0\nM900 K%s; pressure advance\nM104' % k, 1)
                path = Path(directory) / source.name
                path.write_text(text)
                paths.append(path)
            result = compile_job(paths, [p.name for p in paths], self.config, True)
            job = result['job'].decode()
            self.assertIn('M900 K0.082; pressure advance', job)
            self.assertIn('M900 K0.13', job[job.index('; OCP SEGMENT 2'):])
            self.assertTrue(result['report']['linear_advance_diagnostic'])
            self.assertFalse(any(line.startswith('M900') for line in result['dry_run'].decode().splitlines()))

    def test_unspecified_subsequent_setting_keeps_inherited_state(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / 'segment1.gcode'
            first.write_text((self.root / 'segment1.gcode').read_text().replace('G92 E0\nM104', 'G92 E0\nM900 K0.082\nM104', 1))
            result = compile_job([first, self.root / 'segment2.gcode'], ['a.gcode', 'b.gcode'], self.config)
            self.assertEqual(result['job'].decode().count('\nM900 K0.082\n'), 1)
