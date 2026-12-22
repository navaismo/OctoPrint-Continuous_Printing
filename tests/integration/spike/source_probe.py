"""Inspect public signatures and selected implementation facts, without connecting."""
import inspect
import hashlib
import json
import octoprint
import octoprint.server
from octoprint.printer import PrinterInterface
from octoprint.printer.standard import Printer
try:
    from octoprint.plugins.serial_connector.serial_comm import MachineCom
except ImportError:
    from octoprint.util.comm import MachineCom

names = ['commands', 'pause_print', 'resume_print', 'cancel_print', 'job_on_hold', 'set_job_on_hold']
methods = {}
for name in ('sendCommand', '_handle_ok', '_handle_resend_request', '_atcommand_pause_queuing'):
    method = getattr(MachineCom, name, None)
    if method:
        source = inspect.getsource(method)
        methods[name] = {'signature': str(inspect.signature(method)),
                         'source_lines': len(source.splitlines()),
                         'source_sha256': hashlib.sha256(source.encode()).hexdigest(),
                         'source_features': [token for token in ('_job_queue', '_command_queue', '_sendCommand',
                                             '_resend', '_clear_to_send', 'on_sent', 'tags', 'setPause') if token in source]}
print(json.dumps({'octoprint': octoprint.__version__,
                  'public_signatures': {n: str(inspect.signature(getattr(PrinterInterface, n))) for n in names},
                  'commands_source': inspect.getsource(Printer.commands),
                  'methods': methods}, sort_keys=True))
