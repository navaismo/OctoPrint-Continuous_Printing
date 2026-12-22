"""Disposable observation-only plugin; synchronous tracing is for experiments only."""
import json
import os
import time
import threading
import octoprint.plugin


class Probe(octoprint.plugin.StartupPlugin):
    pass


__plugin_implementation__ = Probe()


def record(phase, cmd, tags=None):
    item = {'ns': time.monotonic_ns(), 'phase': phase, 'data': str(cmd), 'tags': sorted(tags or ())}
    with open(os.environ['OCP_SPIKE_TRACE'], 'a', encoding='utf-8') as stream:
        stream.write(json.dumps(item, sort_keys=True) + '\n')


def observe(comm, phase, cmd, cmd_type, gcode, *args, **kwargs):
    record(phase, cmd, kwargs.get('tags'))
    if phase == 'queuing' and cmd == 'M117 SPK_C_DENY':
        # The temporary hybrid experiment suppresses only this exact synthetic test command.
        record('experiment_suppressed', cmd, kwargs.get('tags'))
        return (None,)
    if phase == 'queuing' and cmd == 'M117 SPK_TRIGGER_PLUGIN':
        # Only this disposable VIRTUAL-only test plugin submits the synthetic command.
        threading.Thread(target=lambda: __plugin_implementation__._printer.commands(
            ['M117 SPK_PLUGIN_COMMAND'], tags={'source:plugin', 'plugin:ocp_spike_probe'}), daemon=True).start()


def receive(comm, line, *args, **kwargs):
    record('received', line)
    return line


def atcommand(comm, phase, command, parameters, *args, **kwargs):
    record('at_' + phase, command + ' ' + parameters, kwargs.get('tags'))


__plugin_name__ = 'OCP Spike Probe'
__plugin_pythoncompat__ = '>=3.9,<4'
__plugin_hooks__ = {
    'octoprint.comm.protocol.gcode.queuing': observe,
    'octoprint.comm.protocol.gcode.queued': observe,
    'octoprint.comm.protocol.gcode.sent': observe,
    'octoprint.comm.protocol.gcode.received': receive,
    'octoprint.comm.protocol.atcommand.queuing': atcommand,
}
