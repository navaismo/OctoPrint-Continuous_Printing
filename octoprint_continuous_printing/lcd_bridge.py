"""Optional integration using the installed LCD plugin's existing drawing clients."""
from importlib import import_module
import queue
import threading
import time


class LcdBridge:
    def __init__(self, plugin_manager, printer, logger):
        self.plugin_manager = plugin_manager
        self.printer = printer
        self.logger = logger
        self.events = queue.Queue()
        self.lock = threading.Lock()
        self.generation = 0
        self.path = None
        self.active = False
        self.last_elapsed = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def begin(self, path, total):
        with self.lock:
            self.generation += 1
            self.path = path
            self.active = True
            self.last_elapsed = None
            generation = self.generation
        self.events.put((generation, {'type': 'begin', 'total_layers': total}))

    def end(self):
        with self.lock:
            self.generation += 1
            self.active = False
            self.path = None

    def emit(self, event):
        with self.lock:
            if not self.active:
                return
            generation = self.generation
        self.events.put((generation, dict(event)))

    def _valid(self, generation):
        with self.lock:
            return self.active and generation == self.generation

    def _plugin(self):
        module = self.plugin_manager.get_plugin('LCD_E3V3SE')
        return getattr(module, '__plugin_implementation__', None) if module else None

    def _ready(self, lcd):
        # Initial metadata and thumbnail belong to the LCD plugin. Its event is
        # not a reliable completion signal across selections, so inspect the
        # existing render lifecycle for this file instead.
        return (lcd is not None and getattr(lcd, 'file_path', None) == self.path
                and not getattr(lcd, '_metadata_running', True)
                and getattr(lcd, '_render_attempted', False)
                and getattr(lcd, 'sent_imagemap', False)
                and getattr(lcd, '_active_protocol', None) in ('v1', 'v2'))

    def _elapsed(self):
        lcd = self._plugin()
        if not self.active or not self._ready(lcd) or lcd._active_protocol != 'v1':
            return
        progress = (self.printer.get_current_data() or {}).get('progress') or {}
        seconds = progress.get('printTime')
        if type(seconds) not in (int, float):
            return
        minutes = max(0, int(seconds // 60))
        if minutes != self.last_elapsed:
            lcd.send_M9000_cmd('T%d' % minutes)
            self.last_elapsed = minutes

    def _run(self):
        while True:
            try:
                generation, event = self.events.get(timeout=15)
            except queue.Empty:
                try:
                    self._elapsed()
                except Exception:
                    self.logger.exception('Could not update LCD elapsed time')
                continue
            try:
                self._handle(generation, event)
                self._elapsed()
            except Exception:
                self.logger.exception('Continuous Printing LCD update failed')
            finally:
                self.events.task_done()

    def _handle(self, generation, event):
        lcd = self._plugin()
        if lcd is None or not self._valid(generation):
            if lcd is None and event['type'] == 'begin':
                self.logger.info('LCD_E3V3SE not installed or not enabled; continuing without LCD updates')
            return
        required = ('file_path', '_metadata_running', '_render_attempted', 'sent_imagemap',
                    '_active_protocol', 'send_M9000_cmd', '_draw', '_legacy', '_settings',
                    'extract_thumbnail_from_content', 'decode_base64_image')
        if not all(hasattr(lcd, name) for name in required):
            self.logger.warning('Installed LCD plugin does not expose the compatible drawing lifecycle')
            return
        # The LCD plugin owns its initial render and ACK lifecycle. Never run a
        # second transfer or send metadata while that render is active.
        deadline = time.monotonic() + 120
        while self._valid(generation) and time.monotonic() < deadline:
            if self._ready(lcd):
                break
            time.sleep(.1)
        else:
            self.logger.warning('LCD initial render did not become ready; continuous updates skipped')
            return
        if not self._valid(generation):
            return
        kind = event['type']
        if kind == 'begin':
            self.logger.info('LCD_E3V3SE compatible: M9001 protocol=%s total_layers=%s', lcd._active_protocol, event['total_layers'])
            lcd.send_M9000_cmd('L%d' % event['total_layers'])
        elif kind == 'layer':
            self.printer.commands('M73 L%d' % event['global_layer'], tags={'ignore_blocker'})
            if lcd._active_protocol == 'v2':
                lcd.send_M9000_cmd('D1')
        elif kind == 'segment':
            name = ''.join(c if 32 <= ord(c) < 127 and c not in ';*"' else ' '
                           for c in event.get('name', 'Print'))[:49]
            lcd.send_M9000_cmd('N"' + name + '"')
            height = event.get('layer_height_mm')
            if lcd._active_protocol == 'v2':
                microns = round(height * 1000) if type(height) in (int, float) and 0 < height <= 65.535 else 0
                lcd.send_M9000_cmd('H%d' % microns)
                lcd.send_M9000_cmd('D1')
            if event['segment'] == 1 or not lcd._settings.get(['enable_gcode_preview']):
                self.logger.debug('LCD segment=%d initial thumbnail owned by LCD plugin or preview disabled', event['segment'])
                return
            payload = lcd.extract_thumbnail_from_content('\n'.join(event.get('thumbnail_lines', [])))
            if not payload:
                self.logger.warning('LCD thumbnail unavailable for segment=%d', event['segment'])
                return
            self.logger.info('LCD thumbnail transfer start segment=%d protocol=%s', event['segment'], lcd._active_protocol)
            # Reuse the installed package's image conversion, protocol clients,
            # connection generation, and acknowledgement handling unchanged.
            card = import_module('octoprint_LCD_E3V3SE.print_card')
            pixels = card.rgb565(lcd.decode_base64_image(payload),
                                 fit_model=bool(lcd._settings.get(['fit_thumbnail_to_area'])))
            if lcd._active_protocol == 'v1':
                lcd._legacy.render(pixels)
                self.logger.info('LCD thumbnail transfer complete segment=%d protocol=v1', event['segment'])
                return
            for attempt in range(30):
                if not self._valid(generation) or not self._ready(lcd):
                    return
                try:
                    lcd._draw.render(card.card_operations(pixels))
                    if self._valid(generation):
                        lcd.send_M9000_cmd('D1')
                    self.logger.info('LCD thumbnail transfer complete segment=%d protocol=v2', event['segment'])
                    return
                except RuntimeError as error:
                    if 'BUSY' not in str(error) or attempt == 29:
                        self.logger.warning('LCD thumbnail transfer failed segment=%d attempt=%d: %s', event['segment'], attempt+1, error)
                        raise
                    self.logger.warning('LCD BUSY segment=%d retry=%d', event['segment'], attempt+1)
                    time.sleep(1)
