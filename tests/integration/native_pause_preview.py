"""Check native pauses in an ordinary synthetic VIRTUAL-only OctoPrint job."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import octoprint


def request(port, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request('http://127.0.0.1:%d%s' % (port, path), data=data,
        headers={'X-Api-Key': 'A' * 32, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=5) as response:
        result = response.read()
        return json.loads(result) if result else None


def until(fn, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = fn()
            if result:
                return result
        except (OSError, ValueError, urllib.error.HTTPError):
            pass
        time.sleep(.1)
    raise RuntimeError('virtual integration timed out')


def main(report_path, preview_path):
    report = json.loads(Path(report_path).read_text())
    names = [c['id'] for c in report['checkpoints']]
    assert names == ['insert_s1', 'reposition_s1', 'insert_s2']
    preview = Path(preview_path).read_text().splitlines()
    with tempfile.TemporaryDirectory(prefix='ocp-native-pause-') as base:
        root = Path(base)
        (root / 'uploads').mkdir()
        # Follow preview boundaries without submitting its source or motion commands.
        fixture = ['M117 START']
        found = []
        for line in preview:
            if line.startswith('; OCP BEGIN '):
                fixture.append('M117 ' + line[len('; OCP BEGIN '):].replace(' ', '_'))
            elif line.startswith('; OCP CHECKPOINT '):
                name = line[len('; OCP CHECKPOINT '):].split(':', 1)[0]
                found.append(name)
                fixture.extend(['M117 BEFORE_' + name, '@pause', 'M117 AFTER_' + name, 'G4 P500'])
        assert found == names
        fixture.extend(['M117 COMPLETE', 'G4 P500'])
        (root / 'uploads' / 'workflow.gcode').write_text('\n'.join(fixture) + '\n')
        (root / 'config.yaml').write_text(
            'api:\n  key: ' + 'A' * 32 + '\n'
            'serial:\n  autoconnect: false\n'
            'server:\n  firstRun: false\n  onlineCheck:\n    enabled: false\n'
            'plugins:\n  virtual_printer:\n    enabled: true\n'
            '  _disabled:\n  - announcements\n  - pluginmanager\n  - softwareupdate\n  - discovery\n  - tracking\n')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        log = root / 'server.log'
        args = [sys.executable, '-m', 'octoprint', 'serve', '--basedir', base, '--host', '127.0.0.1', '--port', str(port)]
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            args.append('--iknowwhatimdoing')
        with log.open('w') as output:
            process = subprocess.Popen(args, stdout=output, stderr=subprocess.STDOUT)
            try:
                until(lambda: 'Listening on http' in log.read_text(errors='replace'), 60)
                assert 'VIRTUAL' in request(port, '/api/connection')['options']['ports']
                request(port, '/api/connection', {'command': 'connect', 'port': 'VIRTUAL', 'baudrate': 115200})
                until(lambda: request(port, '/api/connection')['current']['state'] == 'Operational', 60)
                request(port, '/api/files/local/workflow.gcode', {'command': 'select', 'print': True})
                positions = []
                for name in names:
                    job = until(lambda: (lambda j: j if j['state'] == 'Paused' else None)(request(port, '/api/job')))
                    positions.append(job['progress']['filepos'])
                    assert positions[-1] is not None and (len(positions) == 1 or positions[-1] > positions[-2])
                    request(port, '/api/job', {'command': 'pause', 'action': 'resume'})
                    until(lambda: request(port, '/api/job')['state'] != 'Paused')
                until(lambda: request(port, '/api/job')['state'] == 'Operational')
                print(json.dumps({'octoprint': octoprint.__version__, 'endpoint': 'VIRTUAL',
                    'checkpoint_order': names, 'paused_file_positions': positions,
                    'resumes': len(positions), 'result': 'PASS',
                    'scope': 'preview-derived boundary sequence; no source commands, scripts, state reconciliation or physical clearance'}))
            except Exception:
                print(log.read_text(errors='replace')[-8000:], file=sys.stderr)
                raise
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
