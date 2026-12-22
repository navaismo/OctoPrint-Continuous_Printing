"""Bounded asynchronous diagnostics in OctoPrint's configured log directory."""
import logging
from logging.handlers import QueueHandler, QueueListener, RotatingFileHandler
import os
import queue
import threading

_lock = threading.Lock()
_listener = None
_handler = None
_queue_handler = None
_logger = logging.getLogger('octoprint.plugins.continuous_printing.diagnostics')
_logger.propagate = False


def configure(log_dir, debug=False):
    global _listener, _handler, _queue_handler
    with _lock:
        path = os.path.join(log_dir, 'plugin_continuous_printing.log')
        if _handler is None or _handler.baseFilename != os.path.abspath(path):
            if _listener:
                _listener.stop()
                _logger.removeHandler(_queue_handler)
                _handler.close()
            for stale in list(_logger.handlers):
                if getattr(stale, '_ocp_diagnostics', False):
                    stale._ocp_listener.stop()
                    stale._ocp_sink.close()
                    _logger.removeHandler(stale)
            os.makedirs(log_dir, exist_ok=True)
            _handler = RotatingFileHandler(path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding='utf-8')
            _handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
            _queue_handler = QueueHandler(queue.Queue())
            _listener = QueueListener(_queue_handler.queue, _handler)
            _queue_handler._ocp_diagnostics = True
            _queue_handler._ocp_listener = _listener
            _queue_handler._ocp_sink = _handler
            _logger.addHandler(_queue_handler)
            _listener.start()
        _logger.setLevel(logging.DEBUG if debug else logging.INFO)
    return _logger


def set_debug(enabled):
    _logger.setLevel(logging.DEBUG if enabled else logging.INFO)


def logger():
    return _logger
