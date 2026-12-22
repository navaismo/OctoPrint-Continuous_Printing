"""Preview cache and compilation analysis reuse regression checks."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from octoprint_continuous_printing import ux, workflow


class AnalysisReuseTests(unittest.TestCase):
    def setUp(self):
        with ux._preview_cache_lock:
            ux._preview_cache.clear()
            ux._preview_cache_size = 0
        self.root = Path(__file__).parent / 'fixtures' / 'virtual'

    def test_preview_cache_uses_content_and_returns_independent_data(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'part.gcode'
            source.write_bytes((self.root / 'segment1.gcode').read_bytes())
            with patch.object(ux, '_inspect_uncached', wraps=ux._inspect_uncached) as inspect:
                first = ux.inspect_source(source)
                first['name'] = 'changed only in memory'
                second = ux.inspect_source(source)
                self.assertEqual(inspect.call_count, 1)
                self.assertEqual(second['name'], 'part.gcode')
                source.write_bytes(source.read_bytes().replace(b'synthetic', b'Synthetic', 1))
                changed = ux.inspect_source(source)
                self.assertEqual(inspect.call_count, 2)
                self.assertNotEqual(second['sha256'], changed['sha256'])

    def test_compilation_analyzes_each_segment_once(self):
        paths = [self.root / 'segment1.gcode', self.root / 'segment2.gcode']
        config = {'manual_alignment': True, 'limits': [[0, 220], [0, 220], [0, 250]],
                  'parking_xy': [0, 220], 'z_lift_mm': 50}
        with patch.object(workflow, 'analyze_segment', wraps=workflow.analyze_segment) as analyze, \
                patch('octoprint_continuous_printing.virtual_compiler.analyze_segment') as repeated:
            result = workflow.compile_job(paths, [p.name for p in paths], config, True)
            self.assertEqual(analyze.call_count, 2)
            repeated.assert_not_called()
            self.assertEqual(len(result['report']['checkpoints']), 3)
