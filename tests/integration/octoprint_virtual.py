"""Exercise only OctoPrint's bundled VIRTUAL printer in a disposable server."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import octoprint


def request(port, path, payload=None):
    headers = {'X-Api-Key': 'A' * 32, 'Content-Type': 'application/json'}
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request('http://127.0.0.1:%d%s' % (port, path), data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=4) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def until(fn, timeout=30):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = fn()
            if last:
                return last
        except (OSError, ValueError, urllib.error.HTTPError):
            pass
        time.sleep(0.2)
    raise RuntimeError('virtual integration timeout: %s' % last)


with tempfile.TemporaryDirectory(prefix='ocp-virtual-') as base:
    root = Path(base)
    (root / 'uploads').mkdir()
    # Timing-only commands: this file is sent solely to the in-process virtual endpoint.
    (root / 'uploads' / 'normal.gcode').write_text('G90\n' + 'G4 P1000\n' * 20 + 'M400\n')
    (root / 'config.yaml').write_text(
        'api:\n  key: ' + 'A' * 32 + '\n'
        'serial:\n  autoconnect: false\n'
        'server:\n  firstRun: false\n  onlineCheck:\n    enabled: false\n'
        'plugins:\n  virtual_printer:\n    enabled: true\n'
        '  _disabled:\n  - announcements\n  - pluginmanager\n  - softwareupdate\n  - discovery\n  - tracking\n')
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    log = root / 'server.log'
    command = [sys.executable, '-m', 'octoprint', 'serve', '--basedir', base, '--host', '127.0.0.1', '--port', str(port)]
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        command.append('--iknowwhatimdoing')
    with log.open('w') as output:
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT)
        try:
            until(lambda: 'Listening on http' in log.read_text(errors='replace'), timeout=60)
            if 'Continuous Printing (0.0.1)' not in log.read_text(errors='replace'):
                raise RuntimeError('Continuous Printing was not loaded in the virtual test')
            connection = request(port, '/api/connection')
            assert 'VIRTUAL' in connection['options']['ports'], 'virtual endpoint unavailable'
            request(port, '/api/connection', {'command': 'connect', 'port': 'VIRTUAL', 'baudrate': 115200})
            until(lambda: request(port, '/api/connection')['current']['state'] == 'Operational', timeout=60)
            request(port, '/api/printer/command', {'commands': ['M115', 'M400']})
            request(port, '/api/files/local/normal.gcode', {'command': 'select', 'print': True})
            until(lambda: request(port, '/api/job')['state'] == 'Printing')
            request(port, '/api/job', {'command': 'pause', 'action': 'pause'})
            until(lambda: request(port, '/api/job')['state'] == 'Paused')
            request(port, '/api/job', {'command': 'pause', 'action': 'resume'})
            until(lambda: request(port, '/api/job')['state'] == 'Printing')
            request(port, '/api/job', {'command': 'cancel'})
            until(lambda: request(port, '/api/job')['state'] == 'Operational')
            print('OctoPrint %s: VIRTUAL connect, command, print, pause, resume and cancel passed' % octoprint.__version__)
        except Exception:
            print(log.read_text(errors='replace')[-10000:], file=sys.stderr)
            raise
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
