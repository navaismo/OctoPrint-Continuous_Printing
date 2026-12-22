import unittest
from dataclasses import replace
from octoprint_continuous_printing.core.modal_state import State, apply
from octoprint_continuous_printing.core.parser import ValidationError, parse
from test_core import PROFILE


class ArcTests(unittest.TestCase):
    def setUp(self):
        self.p = replace(PROFILE, workspace_planes=False)
        self.s = State()
        for l in parse('G28\nG90\nM83\nG1 X10 Y10 Z1 F1000'):
            apply(self.s, l, self.p, 'startup')

    def test_helical_full_circle_and_relative_extrusion(self):
        apply(self.s, parse('G3 Z2 I2 J0 E0.4 F500')[0], self.p, 'body')
        self.assertEqual(self.s.xyz, (10, 10, 2))
        self.assertAlmostEqual(self.s.e_delta, .4)
        self.assertEqual(self.s.feed, 500)

    def test_endpoint_inside_but_arc_outside(self):
        with self.assertRaisesRegex(ValidationError, 'trajectory outside'):
            apply(self.s, parse('G3 I-11 J0')[0], self.p, 'body')
        self.assertEqual(self.s.xyz, (10, 10, 1))

    def test_quarter_arc_and_relative_xyz(self):
        apply(self.s, parse('G91')[0], self.p, 'body')
        apply(self.s, parse('G3 X-2 Y2 I-2 J0 E1')[0], self.p, 'body')
        self.assertEqual(self.s.xyz, (8, 12, 1))
        self.assertEqual(self.s.e_delta, 1)

    def test_p_requires_confirmed_capability(self):
        with self.assertRaisesRegex(ValidationError, 'ARC_P_CIRCLES'):
            apply(self.s, parse('G3 I2 P1')[0], self.p, 'body')
        p = replace(self.p, arc_p_circles=True)
        apply(self.s, parse('G3 I2 P1')[0], p, 'body')
        with self.assertRaises(ValidationError):
            apply(self.s, parse('G3 I2 P1.5')[0], p, 'body')

    def test_invalid_center_radius_and_unknown_plane(self):
        for code in ('G2 X20', 'G2 I0 J0', 'G2 X20 I2', 'G2 X12 I2 R4'):
            with self.subTest(code=code), self.assertRaises(ValidationError):
                apply(self.s, parse(code)[0], self.p, 'body')
        with self.assertRaisesRegex(ValidationError, 'plane is unknown'):
            apply(self.s, parse('G3 I2')[0], replace(self.p, workspace_planes=None), 'body')

    def test_g17_capability_and_modal_plane(self):
        with self.assertRaises(ValidationError):
            apply(self.s, parse('G17')[0], self.p, 'body')
        p = replace(self.p, workspace_planes=True)
        apply(self.s, parse('G17')[0], p, 'body')
        apply(self.s, parse('G3 I2')[0], p, 'body')


if __name__ == '__main__':
    unittest.main()
