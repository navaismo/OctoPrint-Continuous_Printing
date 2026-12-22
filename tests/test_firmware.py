import unittest
from dataclasses import replace
from octoprint_continuous_printing.core.modal_state import State, apply
from octoprint_continuous_printing.core.parser import ValidationError, parse
from test_core import PROFILE


class FirmwareTests(unittest.TestCase):
    def test_limits_and_overrides_are_recorded(self):
        s = State()
        for line in parse('M201 X2200 Y2200\nM203 X700\nM205 X7 Y7\nM205 Y8\nM220 S100\nM221 S95\nG21'):
            apply(s, line, PROFILE, 'startup')
        self.assertEqual(dict(s.motion_limits)['M205Y'], 8)
        self.assertEqual(s.speed_percent, 100)
        self.assertEqual(s.flow_percent, 95)

    def test_gated_firmware_commands(self):
        s = State()
        for code in ('M73 L1', 'M413 S0', 'M420 S1 Z0', 'M84 X Y E'):
            with self.subTest(code=code), self.assertRaisesRegex(ValidationError, 'unverified'):
                apply(s, parse(code)[0], PROFILE, 'shutdown')
        p = replace(PROFILE, verified_commands=('M73', 'M73_L', 'M413', 'M420', 'M84'), mesh_verified=True)
        for code in ('M73 L1', 'M413 S0', 'M420 S1 Z0', 'M84 X Y E'):
            apply(s, parse(code)[0], p, 'shutdown')
        self.assertEqual(s.leveling, (1, 0))
        with self.assertRaises(ValidationError):
            apply(s, parse('M84 X Y E')[0], p, 'body')
        with self.assertRaisesRegex(ValidationError, 'mesh availability'):
            apply(s, parse('M420 S1 Z0')[0], replace(p, mesh_verified=False), 'startup')


if __name__ == '__main__':
    unittest.main()
