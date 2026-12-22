import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from octoprint_continuous_printing.core.compiler import compile_job
from octoprint_continuous_printing.core.models import MachineProfile, Segment
from octoprint_continuous_printing.core.modal_state import State, apply
from octoprint_continuous_printing.core.parser import ValidationError, parse

ROOT = Path(__file__).parent
PROFILE = MachineProfile('synthetic', (0, 0, 0), (220, 220, 250), 250, 100)


def segments():
    return [Segment(str(ROOT / 'fixtures' / 'segment1.gcode'), 9, 16, advance_after_mm=100),
            Segment(str(ROOT / 'fixtures' / 'segment2.gcode'), 9, 16)]


class CoreTests(unittest.TestCase):
    def test_golden_determinism_and_sources(self):
        segs = segments()
        before = [Path(s.path).read_bytes() for s in segs]
        artifact, manifest, report = compile_job(PROFILE, segs)
        self.assertEqual(artifact, (ROOT / 'golden' / 'two_segments.gcode').read_bytes())
        self.assertEqual((artifact, manifest, report), compile_job(PROFILE, segs))
        self.assertEqual(before, [Path(s.path).read_bytes() for s in segs])
        self.assertEqual(artifact.count(b'G28\n'), 1)
        self.assertEqual(artifact.count(b'; synthetic startup and initial wipe'), 1)
        self.assertEqual(artifact.count(b'M104 S0\n'), 1)
        self.assertEqual(artifact.count(b'M140 S0\n'), 1)
        self.assertEqual(artifact.count(b'OCP CHECKPOINT insert_'), 2)
        self.assertEqual(artifact.count(b'OCP CHECKPOINT reposition_'), 1)
        self.assertEqual(manifest['compiled']['sha256'], hashlib.sha256(artifact).hexdigest())
        self.assertFalse(manifest['live_print_approved'])
        self.assertEqual(report['result'], 'pass_compile_only')
        self.assertEqual(len(manifest['source_map']) + len(manifest['omitted_lines']), 38)

    def test_parser_rejects_hostile_syntax(self):
        for code in ['G1 X1 X2', 'G1 Xnan', 'G1 X1 G28', 'N1 G28*2', '@OCP_CHECKPOINT x', 'G1 X1e999']:
            with self.subTest(code=code), self.assertRaises(ValidationError):
                parse(code)
        self.assertEqual(parse('G1 X1 ; comment\r\n')[0].comment, 'comment')

    def test_unsupported_and_bad_ranges(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'source.gcode'
            base = Path(segments()[0].path).read_text()
            for old, new in [('G1 X10 E1 F600', 'G2 X10 E1 F600'),
                             ('G1 X10 E1 F600', 'G1 X999 E1 F600'),
                             ('; OCP_LAYER:2', '; missing'),
                             ('M104 S200', 'M104 S999')]:
                p.write_text(base.replace(old, new, 1))
                with self.subTest(new=new), self.assertRaises(ValidationError):
                    compile_job(PROFILE, [replace(segments()[0], path=str(p)), segments()[1]])
        with self.assertRaises(ValidationError):
            compile_job(PROFILE, [replace(segments()[0], advance_after_mm=None), segments()[1]])

    def test_boundary_state_and_extrusion(self):
        s = State()
        for line in parse('G28\nG90\nM83\nG1 X10 F1000\nG1 E-2\nG1 E1'):
            apply(s, line, PROFILE, 'startup')
        self.assertEqual(s.retract, 1)
        self.assertEqual(s.e_delta, -1)
        apply(s, parse('G92 E0')[0], PROFILE, 'body')
        self.assertEqual(s.retract, 1)
        with self.assertRaises(ValidationError):
            apply(s, parse('G28')[0], PROFILE, 'body')
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'changed.gcode'
            p.write_text(Path(segments()[0].path).read_text().replace('G1 X0 Z0.2 F1200\n; shutdown', 'G1 X1 Z0.2 F1200\n; shutdown'))
            with self.assertRaisesRegex(ValidationError, 'boundary machine state'):
                compile_job(PROFILE, [replace(segments()[0], path=str(p)), segments()[1]])

    def test_g90_resets_extruder_override(self):
        state = State()
        for line in parse('G28\nM83\nG90'):
            apply(state, line, PROFILE, 'startup')
        apply(state, parse('G1 X1 F100')[0], PROFILE, 'startup')
        self.assertFalse(state.relative_e)


if __name__ == '__main__':
    unittest.main()
