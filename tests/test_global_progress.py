"""Global progress retains frequent source updates and never moves backwards."""
import re
import tempfile
import unittest
from pathlib import Path

from octoprint_continuous_printing.workflow import compile_job


class GlobalProgressTests(unittest.TestCase):
    def compile(self, with_estimates):
        root = Path(__file__).parent / 'fixtures' / 'virtual'
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        paths = []
        for i in range(2):
            source = root / ('segment%d.gcode' % (i + 1))
            text = source.read_text().replace('M73 P50 R1', '\n'.join([
                'M73 P0 R3', 'M73 P25 R2', 'M73 P50 R1', 'M73 P40 R1', 'M73 P75 R1', 'M73 P100 R0']))
            if with_estimates:
                text += '\n; estimated printing time (normal mode) = %dm\n' % (1 if i == 0 else 3)
            path = Path(directory.name) / source.name
            path.write_text(text)
            paths.append(path)
        config = {'manual_alignment': True, 'limits': [[0, 220], [0, 220], [0, 250]],
                  'parking_xy': [0, 220], 'z_lift_mm': 50}
        return compile_job(paths, [p.name for p in paths], config, True)

    def percentages(self, data):
        return [int(match.group(1)) for line in data.decode().splitlines()
                if (match := re.match(r'^M73 P(\d+)(?:\s|$)', line))]

    def test_time_weighted_intermediate_updates_and_dry_run(self):
        result = self.compile(True)
        expected = [0, 6, 12, 18, 25, 43, 62, 81, 99, 100]
        self.assertEqual(self.percentages(result['job']), expected)
        self.assertEqual(self.percentages(result['dry_run']), expected)
        self.assertIn(b'; OCP ORIGINAL_PROGRESS M73 P40 R1', result['job'])
        self.assertEqual(len(result['report']['checkpoints']), 3)
        self.assertIn('slicer time', result['report']['progress_basis'])

    def test_missing_time_uses_layer_count_weights(self):
        values = self.percentages(self.compile(False)['job'])
        self.assertEqual(values, [0, 12, 25, 37, 50, 62, 75, 87, 99, 100])
        self.assertEqual(values, sorted(values))
