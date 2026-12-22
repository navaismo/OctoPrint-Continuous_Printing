"""Orca display messages remain separate from strict motion parsing."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from octoprint_continuous_printing.core.parser import ValidationError, parse
from octoprint_continuous_printing.core.conditional import analyze_segment
from octoprint_continuous_printing.dry_run import compile_dry_run
from octoprint_continuous_printing.ux import inspect_source
from octoprint_continuous_printing.virtual_compiler import compile_virtual

ROOT = Path(__file__).parent / 'fixtures' / 'virtual'


class DisplayMessageTests(unittest.TestCase):
    def test_free_text_and_strict_motion(self):
        lines = parse('m117 Ready for PETG!\nM117 DASHBOARD_LAYER_INDICATOR 1\nM73 P2 R7 L1\nM117\n')
        self.assertEqual(lines[0].text, 'Ready for PETG!')
        self.assertEqual(lines[1].text, 'DASHBOARD_LAYER_INDICATOR 1')
        self.assertEqual(lines[2].params, {'P': 2, 'R': 7, 'L': 1})
        self.assertEqual(lines[3].text, '')
        for bad in ('G1 Xoops', 'G1 X1 M117 text', 'G1 X1 X2', 'G3 X1 Y2 Ibad'):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                parse(bad)

    def test_analysis_unified_and_dry_run(self):
        config = json.loads((ROOT / 'config.json').read_text())
        config.update(observer_markers=True, dry_run_z_offset_mm=10)
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for i in (1, 2):
                text = (ROOT / ('segment%d.gcode' % i)).read_text()
                text = text.replace(';LAYER_CHANGE\n', ';LAYER_CHANGE\nM117 DASHBOARD_LAYER_INDICATOR 1\nM73 L1\nM117 Printing PETG segment\n', 1)
                text = text.replace('M73 P50 R1', 'M73 P2 R7')
                path = Path(folder) / ('part%d.gcode' % i)
                path.write_text(text)
                paths.append(path)
            self.assertEqual([inspect_source(p)['layers'] for p in paths], [2, 2])
            self.assertTrue(all(inspect_source(p)['paths'] for p in paths))
            candidate, report = compile_virtual(paths, config)
            text = candidate.decode()
            self.assertEqual(report['layers'], 4)
            self.assertEqual(text.count('M117 Printing PETG segment'), 2)
            self.assertEqual(text.count('; OCP ORIGINAL_LAYER_INDICATOR M117 DASHBOARD_LAYER_INDICATOR 1'), 2)
            self.assertEqual(text.count('@OCP_LAYER '), 4)
            self.assertFalse(any(x.startswith(('M73 L', 'M117 DASHBOARD_LAYER_INDICATOR')) for x in text.splitlines()))
            dry, _ = compile_dry_run(candidate, config)
            self.assertEqual(dry.count(b'@OCP_LAYER '), 4)
            self.assertEqual(dry.count(b'@pause'), 3)

    def test_display_reports_between_retraction_and_spiral_hop(self):
        source = Path(os.environ.get('OCP_REAL_GCODE_DIR', '/nonexistent')) / 'Star_p2_PETG_7m46s.gcode'
        if not source.is_file():
            self.skipTest('optional real-world Star source not supplied')
        segment = analyze_segment('star', source)
        self.assertTrue(segment['helix_contexts'])
        self.assertTrue(all(c['classification'] == 'NON_DEPOSITING_HELICAL_Z_HOP_TRAVEL'
                            for c in segment['helix_contexts']))


if __name__ == '__main__':
    unittest.main()
