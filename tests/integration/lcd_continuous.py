"""Exercise the bridge with the unmodified LCD plugin and mocked drawing clients."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from octoprint_LCD_E3V3SE import LCD_E3V3SEPlugin
from octoprint_continuous_printing.lcd_bridge import LcdBridge
from octoprint_continuous_printing.observer import read_metadata, JobObserver

fixture = Path('tests/fixtures/lcd-observer-sample.gcode').read_bytes()
metadata = read_metadata(fixture)
for protocol in ('v1', 'v2'):
    lcd = LCD_E3V3SEPlugin()
    lcd._printer = Mock()
    lcd._settings = Mock()
    lcd._settings.get.side_effect = lambda key: key in (['enable_gcode_preview'], ['fit_thumbnail_to_area'])
    lcd._active_protocol = protocol
    lcd._draw = Mock(); lcd._legacy = Mock()
    lcd.file_path = 'job.gcode'
    lcd._metadata_running = False
    lcd._render_attempted = True
    lcd.sent_imagemap = True
    lcd.send_M9000_cmd = Mock()
    manager = Mock()
    manager.get_plugin.return_value = SimpleNamespace(__plugin_implementation__=lcd)
    printer, logger = Mock(), Mock()
    bridge = LcdBridge(manager, printer, logger)
    bridge.begin('job.gcode', metadata['total_layers'])
    observer = JobObserver(metadata)
    for line in fixture.decode().splitlines():
        if line.startswith('@OCP_'):
            command, args = line[1:].split(' ', 1)
            bridge.emit(observer.handle(command, args))
    bridge.events.join()
    assert lcd._draw.render.call_count == (1 if protocol == 'v2' else 0)
    assert lcd._legacy.render.call_count == (1 if protocol == 'v1' else 0)
    assert [c.args[0] for c in printer.commands.call_args_list] == ['M73 L1', 'M73 L2', 'M73 L3', 'M73 L4']
    assert any(c.args[0] == 'L4' for c in lcd.send_M9000_cmd.call_args_list)
    assert any('Blue sample' in c.args[0] for c in lcd.send_M9000_cmd.call_args_list)
    lcd.on_event('PrintPaused', {})
    lcd.on_event('PrintResumed', {})
    assert lcd._draw.render.call_count == (1 if protocol == 'v2' else 0)
    assert lcd._legacy.render.call_count == (1 if protocol == 'v1' else 0)
    assert not logger.exception.called
    bridge.end()
    print(protocol, 'unmodified LCD clients and bridge: PASS')
