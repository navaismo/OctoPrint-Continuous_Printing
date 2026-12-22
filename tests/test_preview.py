import hashlib
import tempfile
import unittest
from pathlib import Path

from octoprint_continuous_printing.preview import build_preview
from test_conditional import SAMPLE


class PreviewTests(unittest.TestCase):
    def test_inert_source_ranges_and_checkpoint_order(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = [Path(temp) / name for name in ('first.gcode', 'second.gcode')]
            for path in paths:
                path.write_text(SAMPLE)
            before = [p.read_bytes() for p in paths]
            preview, report = build_preview(paths)
            self.assertEqual((preview, report), build_preview(paths))
            self.assertTrue(all(not line or line.startswith(';') for line in preview.decode().splitlines()))
            self.assertEqual(report['preview_sha256'], hashlib.sha256(preview).hexdigest())
            self.assertEqual([c['id'] for c in report['checkpoints']], ['insert_s1', 'reposition_s1', 'insert_s2'])
            self.assertFalse(report['executable'])
            self.assertFalse(report['live_print_approved'])
            self.assertEqual([p.read_bytes() for p in paths], before)
            text = preview.decode()
            self.assertEqual(text.count('; SOURCE s1:4 G28'), 1)
            self.assertNotIn('; SOURCE s2:4 G28', text)
            self.assertEqual(sum(line.startswith('; SOURCE s2:') and line.endswith(' M104 S0')
                                 for line in text.splitlines()), 1)
            self.assertEqual(text.count('; PLANNED @pause'), 3)
            self.assertLess(text.index('OCP CHECKPOINT insert_s1'), text.index('OCP CHECKPOINT reposition_s1'))
            self.assertLess(text.index('OCP CHECKPOINT reposition_s1'), text.index('OCP CHECKPOINT insert_s2'))
            self.assertIn('segment state continuity is not established', report['blockers'])
            self.assertEqual(len(report['alignment']['marks']), 2)
            self.assertIsNone(report['alignment']['marks'][0]['coordinates'])
            self.assertIsNone(report['transitions'][0]['relative_displacement_mm'])

    def test_three_segments_have_no_final_reposition(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = [Path(temp) / ('%d.gcode' % n) for n in range(3)]
            for path in paths:
                path.write_text(SAMPLE)
            _, report = build_preview(paths)
            self.assertEqual([c['id'] for c in report['checkpoints']],
                             ['insert_s1', 'reposition_s1', 'insert_s2', 'reposition_s2', 'insert_s3'])
            self.assertEqual(len(report['transitions']), 2)


if __name__ == '__main__':
    unittest.main()
