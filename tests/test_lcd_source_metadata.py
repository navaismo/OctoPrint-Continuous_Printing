"""LCD metadata from slicer source estimates and layer heights."""
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from octoprint_continuous_printing.lcd_bridge import LcdBridge
from octoprint_continuous_printing.observer import JobObserver, read_metadata
from octoprint_continuous_printing.workflow import compile_job


class LcdSourceMetadataTests(unittest.TestCase):
    def make_job(self, omit_second_time=False):
        root = Path(__file__).parent / 'fixtures' / 'virtual'
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        paths = []
        for i in range(2):
            source = root / ('segment%d.gcode' % (i + 1))
            text = source.read_text() + '\n; layer_height = %s\n' % ('0.20' if i == 0 else '0.28')
            if i == 0 or not omit_second_time:
                text += '; estimated printing time (normal mode) = %dm\n' % (2 if i == 0 else 3)
            path = Path(temporary.name) / source.name
            path.write_text(text)
            paths.append(path)
        config = {'manual_alignment': True, 'limits': [[0, 220], [0, 220], [0, 250]],
                  'parking_xy': [0, 220], 'z_lift_mm': 50}
        return compile_job(paths, [p.name for p in paths], config, True)

    def test_global_estimate_and_segment_layer_heights(self):
        result = self.make_job()
        job = result['job'].decode()
        self.assertIn('; layer_height = 0.2\n', job)
        self.assertIn('; OCP SEGMENT_LAYER_HEIGHT 2 0.28\n', job)
        self.assertEqual(next(line for line in job.splitlines() if line.startswith('M73 P0')), 'M73 P0 R5')
        self.assertIn('M73 R4\n', job)
        self.assertIn('M73 R3\n', job)
        self.assertIn('M73 R0\n', job)
        self.assertEqual(result['report']['remaining_time'], 'SOURCE_ESTIMATE_EXCLUDING_PAUSES')
        metadata = read_metadata(result['job'])
        observer = JobObserver(metadata)
        self.assertEqual(observer.handle('OCP_SEGMENT', '1')['layer_height_mm'], 0.2)
        self.assertEqual(observer.handle('OCP_SEGMENT', '2')['layer_height_mm'], 0.28)
        dry = result['dry_run'].decode()
        self.assertFalse(any(re.match(r'^M73\s+.*\bR', line) for line in dry.splitlines()))

    def test_unknown_estimate_is_not_invented(self):
        result = self.make_job(omit_second_time=True)
        self.assertEqual(result['report']['remaining_time'], 'UNAVAILABLE')
        self.assertFalse(any(re.match(r'^M73\s+.*\bR', line) for line in result['job'].decode().splitlines()))

    def test_lcd_v2_segment_height_and_legacy_compatibility(self):
        lcd = SimpleNamespace(file_path='job.gcode', _metadata_running=False, _render_attempted=True,
            sent_imagemap=True, _active_protocol='v2', send_M9000_cmd=Mock(),
            _draw=SimpleNamespace(render=Mock()), _legacy=SimpleNamespace(render=Mock()),
            _settings=SimpleNamespace(get=Mock(return_value=False)),
            extract_thumbnail_from_content=Mock(), decode_base64_image=Mock())
        manager = Mock(); manager.get_plugin.return_value = SimpleNamespace(__plugin_implementation__=lcd)
        bridge = LcdBridge(manager, Mock(), Mock())
        try:
            bridge.begin('job.gcode', 4)
            bridge.emit({'type':'segment', 'segment':1, 'name':'one', 'layer_height_mm':0.2})
            bridge.emit({'type':'segment', 'segment':2, 'name':'two', 'layer_height_mm':0.28})
            bridge.events.join()
            sent = [call.args[0] for call in lcd.send_M9000_cmd.call_args_list]
            self.assertIn('H200', sent); self.assertIn('H280', sent)
            lcd.send_M9000_cmd.reset_mock(); lcd._active_protocol = 'v1'
            bridge.emit({'type':'segment', 'segment':1, 'name':'one', 'layer_height_mm':0.2})
            bridge.events.join()
            self.assertFalse(any(call.args[0].startswith('H') for call in lcd.send_M9000_cmd.call_args_list))
        finally:
            bridge.end()
