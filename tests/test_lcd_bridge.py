import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from octoprint_continuous_printing.lcd_bridge import LcdBridge


class LcdBridgeTests(unittest.TestCase):
    def setUp(self):
        self.lcd = SimpleNamespace(file_path='job.gcode', _metadata_running=False,
            _render_attempted=True, sent_imagemap=True, _active_protocol='v2',
            send_M9000_cmd=Mock(), _draw=SimpleNamespace(render=Mock()),
            _legacy=SimpleNamespace(render=Mock()), _settings=SimpleNamespace(get=Mock(return_value=True)),
            extract_thumbnail_from_content=Mock(return_value='thumbnail'), decode_base64_image=Mock(return_value='image'))
        self.manager = Mock()
        self.manager.get_plugin.return_value = SimpleNamespace(__plugin_implementation__=self.lcd)
        self.printer, self.logger = Mock(), Mock()
        self.bridge = LcdBridge(self.manager, self.printer, self.logger)
        self.bridge.begin('job.gcode', 4)
        self.bridge.events.join()

    def tearDown(self):
        self.bridge.end()

    def test_initial_render_is_reused_and_layers_are_global(self):
        self.bridge.emit({'type': 'segment', 'segment': 1, 'name': 'first', 'thumbnail_lines': []})
        self.bridge.emit({'type': 'layer', 'global_layer': 2})
        self.bridge.events.join()
        self.lcd._draw.render.assert_not_called()
        self.printer.commands.assert_called_once_with('M73 L2', tags={'ignore_blocker'})
        self.assertIn('L4', [c.args[0] for c in self.lcd.send_M9000_cmd.call_args_list])
        self.assertIn('N"first"', [c.args[0] for c in self.lcd.send_M9000_cmd.call_args_list])

    def test_segment_uses_existing_client_and_retries_busy(self):
        self.lcd._draw.render.side_effect = [RuntimeError('M9001 BUSY'), None]
        card = SimpleNamespace(rgb565=Mock(return_value='pixels'), card_operations=Mock(return_value='operations'))
        with patch('octoprint_continuous_printing.lcd_bridge.import_module', return_value=card), patch('octoprint_continuous_printing.lcd_bridge.time.sleep'):
            self.bridge.emit({'type': 'segment', 'segment': 2, 'name': 'second', 'thumbnail_lines': ['image']})
            self.bridge.events.join()
        self.assertEqual(self.lcd._draw.render.call_count, 2)
        card.rgb565.assert_called_once()
        self.assertIn('N"second"', [c.args[0] for c in self.lcd.send_M9000_cmd.call_args_list])

    def test_missing_plugin_and_unknown_elapsed_are_harmless(self):
        self.manager.get_plugin.return_value = None
        self.bridge.emit({'type': 'layer', 'global_layer': 3})
        self.bridge.events.join()
        self.printer.commands.assert_not_called()
        self.manager.get_plugin.return_value = SimpleNamespace(__plugin_implementation__=self.lcd)
        self.lcd._active_protocol = 'v1'
        self.printer.get_current_data.return_value = {'progress': {'printTime': 125}}
        self.bridge._elapsed()
        self.bridge._elapsed()
        self.assertEqual([c.args[0] for c in self.lcd.send_M9000_cmd.call_args_list].count('T2'), 1)
        self.assertFalse(any(c.args[0].startswith('E') for c in self.lcd.send_M9000_cmd.call_args_list))
