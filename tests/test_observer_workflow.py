import json
import unittest
from pathlib import Path

from octoprint_continuous_printing.observer import JobObserver, read_metadata
from octoprint_continuous_printing.workflow import compile_job
from octoprint_continuous_printing.core.parser import ValidationError


class ObserverWorkflowTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).parent / 'fixtures' / 'virtual'
        self.paths = [root / 'segment1.gcode', root / 'segment2.gcode']
        compiler = json.loads((root / 'config.json').read_text())
        compiler['dry_run_z_offset_mm'] = 10
        self.config = {'transport_axis': 'Y', 'fabric_width_mm': 40,
                       'transitions': [{'exit_xy': [10, 20], 'entry_xy': [10, 5], 'gap_mm': 1}],
                       'compiler': compiler}

    def test_metadata_and_dry_run_track_explicit_markers(self):
        result = compile_job(self.paths, ['alpha.gcode', 'beta.gcode'], self.config, True)
        for mode, job in [('print', result['job']), ('dry_run', result['dry_run'])]:
            metadata = read_metadata(job)
            self.assertEqual(metadata['mode'], mode)
            self.assertEqual(metadata['segment_count'], 2)
            self.assertTrue(metadata['explicit_host_markers'])
            self.assertEqual(metadata['names'][2], 'beta.gcode')
            observer = JobObserver(metadata)
            events = []
            for line in job.decode().splitlines():
                if line.startswith('@OCP_'):
                    command, params = line[1:].split(' ', 1)
                    events.append(observer.handle(command, params))
            self.assertEqual(observer.global_layer, metadata['total_layers'])
            self.assertEqual([e['segment'] for e in events if e['type'] == 'segment'], [1, 2])

    def test_unrelated_file_is_ignored_and_invalid_markers_fail(self):
        self.assertIsNone(read_metadata(b'G28\nM73 P50\n'))
        result = compile_job(self.paths, ['a.gcode', 'b.gcode'], self.config)
        observer = JobObserver(read_metadata(result['job']))
        with self.assertRaises(ValueError):
            observer.handle('OCP_SEGMENT', '2')
        with self.assertRaises(ValidationError):
            compile_job(self.paths, ['a', 'b'], dict(self.config, transitions=[]))

    def test_three_segments_get_five_checkpoints(self):
        compiler = dict(self.config['compiler'], next_entries_xyz=[[0, 0, 0.2], [0, 0, 0.2]])
        transition = self.config['transitions'][0]
        config = dict(self.config, compiler=compiler, transitions=[transition, transition])
        result = compile_job(self.paths + self.paths[1:], ['a', 'b', 'c'], config, True)
        self.assertEqual(len(result['dry_run_report']['checkpoints']), 5)
        self.assertEqual(read_metadata(result['job'])['segment_count'], 3)

    def test_lcd_sample_has_two_distinct_embedded_thumbnails(self):
        fixture = Path(__file__).parent / 'fixtures' / 'lcd-observer-sample.gcode'
        metadata = read_metadata(fixture.read_bytes())
        self.assertEqual(metadata['total_layers'], 4)
        self.assertTrue(metadata['thumbnails'][1])
        self.assertTrue(metadata['thumbnails'][2])
        self.assertNotEqual(metadata['thumbnails'][1], metadata['thumbnails'][2])
