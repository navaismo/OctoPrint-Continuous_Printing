"""The dedicated log is bounded and its level can change at runtime."""
import logging
import importlib
from pathlib import Path
import tempfile
import unittest

from octoprint_continuous_printing import diagnostics


class DiagnosticTests(unittest.TestCase):
    def test_level_handler_reuse_and_rotation(self):
        with tempfile.TemporaryDirectory() as directory:
            log = diagnostics.configure(directory, False)
            handler = diagnostics._handler
            self.assertEqual((handler.maxBytes, handler.backupCount), (2 * 1024 * 1024, 3))
            self.assertEqual(log.level, logging.INFO)
            self.assertIs(diagnostics.configure(directory, True), log)
            self.assertIs(diagnostics._handler, handler)
            self.assertEqual(len(log.handlers), 1)
            self.assertEqual(log.level, logging.DEBUG)
            diagnostics.set_debug(False)
            self.assertEqual(log.level, logging.INFO)
            # Exercise the same rotating handler with a smaller test threshold.
            handler.maxBytes = 128
            for i in range(8):
                log.info('rotation message %d %s', i, 'x' * 70)
            diagnostics._queue_handler.queue.join()
            self.assertTrue((Path(directory) / 'plugin_continuous_printing.log').exists())
            self.assertTrue((Path(directory) / 'plugin_continuous_printing.log.1').exists())
            self.assertLessEqual(len(list(Path(directory).glob('plugin_continuous_printing.log.*'))), 3)
            importlib.reload(diagnostics)
            diagnostics.configure(directory)
            self.assertEqual(len(log.handlers), 1)
