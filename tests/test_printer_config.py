"""Profile defaults remain provisional and explicit overrides stay authoritative."""
import os
from pathlib import Path
import unittest

from octoprint_continuous_printing.core.parser import ValidationError
from octoprint_continuous_printing.printer_config import resolve

PROFILE = {'width': 220, 'depth': 220, 'height': 250,
           'formFactor': 'rectangular', 'origin': 'lowerleft'}
ROOT = Path(os.environ.get('OCP_REAL_GCODE_DIR', '/nonexistent'))


class PrinterConfigTests(unittest.TestCase):
    def test_fresh_profile_defaults_are_not_verified_endstops(self):
        result = resolve(PROFILE, {})
        self.assertEqual(result['limits'], [[0, 220], [0, 220], [0, 250]])
        self.assertEqual(result['parking_xy'], [0, 220])
        self.assertEqual(result['bounds_status'], 'PROVISIONAL_REVIEW_ONLY')
        self.assertEqual(result['startup_service_extensions'], [])

    def test_overrides_and_profile_validation(self):
        settings = {'xmin': -13, 'xmax': 220, 'ymin': -15, 'ymax': 227,
                    'zmin': 0, 'zmax': 250, 'parking_x': 1, 'parking_y': 219,
                    'limits_verified': True}
        result = resolve(PROFILE, settings)
        self.assertEqual(result['limits'], [[-13, 220], [-15, 227], [0, 250]])
        self.assertEqual(result['parking_xy'], [1, 219])
        self.assertEqual(result['bounds_status'], 'VERIFIED_OVERRIDE')
        self.assertEqual(resolve(PROFILE, {'xmin': -3, 'limits_verified': True})['bounds_status'], 'PROVISIONAL_REVIEW_ONLY')
        for changes in ({'origin': 'center'}, {'formFactor': 'circular'}, {'height': None}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                resolve(dict(PROFILE, **changes), {})

    @unittest.skipUnless((ROOT / 'Star_p1_PETG_7m48s.gcode').is_file(), 'optional Star source unavailable')
    def test_service_move_expands_only_the_simulation_envelope(self):
        path = ROOT / 'Star_p1_PETG_7m48s.gcode'
        result = resolve(PROFILE, {}, [path])
        self.assertEqual(result['nominal_limits'][0], [0, 220])
        self.assertAlmostEqual(result['limits'][0][0], -2.4)
        self.assertEqual(result['home_xyz'], [0, 0, 0])
        self.assertEqual(result['bounds_status'], 'PROVISIONAL_REVIEW_ONLY')
        self.assertTrue(result['startup_service_extensions'])
        fixed = resolve(PROFILE, {'xmin': 0}, [path])
        self.assertEqual(fixed['limits'][0][0], 0)
