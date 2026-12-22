"""Execute the generated synthetic file on OctoPrint's VIRTUAL printer only."""
import json
import os
from pathlib import Path
import re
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


def until(fn, timeout=300):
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
    assert names == ['insert_1', 'reposition_1', 'insert_2']
    preview = Path(preview_path).read_text()
    dry_run = report.get('kind') == 'MOTION_ONLY_DRY_RUN'
    assert preview.startswith('; DRY RUN' if dry_run else '; VIRTUAL PRINTER ONLY')
    assert preview.count('@pause') == len(names)
    with tempfile.TemporaryDirectory(prefix='ocp-native-pause-') as base:
        root = Path(base)
        (root / 'uploads').mkdir()
        (root / 'uploads' / 'workflow.gcode').write_text(preview)
        host_scripts = report.get('pause_motion_owner') in ('host_scripts', 'dry_run_host_scripts')
        accelerated = report.get('environment') == 'REAL_SOURCE_VIRTUAL'
        if host_scripts:
            (root / 'plugins').mkdir()
            accelerated_code = '''
from octoprint.plugins.virtual_printer import virtual
_original_move = virtual.VirtualPrinter._performMove
_original_wait = virtual.VirtualPrinter._waitForHeatup
def fast_move(self, line):
    old_feed, old_flow = self._feedrate_multiplier, self._flowrate_multiplier
    try:
        self._feedrate_multiplier = old_feed * 1000
        self._flowrate_multiplier = old_flow * 1000
        return _original_move(self, line)
    finally:
        self._feedrate_multiplier, self._flowrate_multiplier = old_feed, old_flow
def fast_heat(self, heater, only_wait_if_higher):
    if heater.startswith("tool"):
        tool = int(heater[4:]); self.temp[tool] = self.targetTemp[tool]
    elif heater == "bed": self.bedTemp = self.bedTargetTemp
    return _original_wait(self, heater, only_wait_if_higher)
virtual.VirtualPrinter._performMove = fast_move
virtual.VirtualPrinter._waitForHeatup = fast_heat
''' if accelerated else ''
            (root / 'plugins' / 'ocp_virtual_observer.py').write_text('''import os
def sent(comm, phase, cmd, cmd_type, gcode, *args, **kwargs):
    with open(os.environ["OCP_VIRTUAL_TRACE"], "a", encoding="utf-8") as f:
        f.write(str(cmd) + "\\n")
__plugin_name__ = "OCP Virtual Observer"
__plugin_pythoncompat__ = ">=3.9,<4"
__plugin_hooks__ = {"octoprint.comm.protocol.gcode.sent": sent}
''' + accelerated_code)
            scripts = root / 'scripts' / 'gcode'
            scripts.mkdir(parents=True)
            pause_script = '''{% if pause_position.x is not none and pause_position.y is not none and pause_position.z is not none and pause_position.e is not none %}
M118 OCP_VIRTUAL_PAUSE_SCRIPT
M400
G91
M83
G1 E-0.8 F2400
G1 Z{{ [50, 250 - pause_position.z] | min }} F900
G90
M83
G1 X10 Y210 F3000
M400
{% else %}
M118 OCP_VIRTUAL_MISSING_PAUSE_POSITION
{% endif %}
'''
            if accelerated:
                pause_script = pause_script.replace('G1 X10 Y210 F3000', 'G1 X0 Y220 F3000')
            if dry_run:
                pause_script = pause_script.replace('G1 E-0.8 F2400\n', '').replace('M83\n', '')
                pause_script = pause_script.replace(' and pause_position.e is not none', '')
            pause_script = pause_script.replace('F900', 'F600')
            (scripts / 'afterPrintPaused').write_text(pause_script)
            resume_script = '''{% if pause_position.x is not none and pause_position.y is not none and pause_position.z is not none and pause_position.e is not none %}
M118 OCP_VIRTUAL_RESUME_SCRIPT
G90
M83
G1 X{{ pause_position.x }} Y{{ pause_position.y }} F3000
G1 Z{{ pause_position.z }} F900
G1 E0.8 F2400
G92 E{{ pause_position.e }}
M83
{% if pause_position.f is not none %}G1 F{{ pause_position.f }}{% endif %}
M400
{% else %}
M118 OCP_VIRTUAL_MISSING_RESUME_POSITION
{% endif %}
'''
            if dry_run:
                resume_script = resume_script.replace('G1 E0.8 F2400\n', '').replace('G92 E{{ pause_position.e }}\n', '').replace('M83\n', '')
                resume_script = resume_script.replace(' and pause_position.e is not none', '')
            resume_script = resume_script.replace('F900', 'F600')
            (scripts / 'beforePrintResumed').write_text(resume_script)
        (root / 'config.yaml').write_text(
            'api:\n  key: ' + 'A' * 32 + '\n'
            'serial:\n  autoconnect: false\n  log: true\n'
            + ('' if host_scripts else 'scripts:\n  gcode:\n    afterPrintPaused: ""\n    beforePrintResumed: ""\n') +
            'server:\n  firstRun: false\n  onlineCheck:\n    enabled: false\n'
            'plugins:\n  virtual_printer:\n    enabled: true\n    simulated_errors: []\n'
            '  _disabled:\n  - announcements\n  - pluginmanager\n  - softwareupdate\n  - discovery\n  - tracking\n')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        log = root / 'server.log'
        args = [sys.executable, '-m', 'octoprint', 'serve', '--basedir', base, '--host', '127.0.0.1', '--port', str(port)]
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            args.append('--iknowwhatimdoing')
        with log.open('w') as output:
            env = dict(os.environ, OCP_VIRTUAL_TRACE=str(root / 'trace.txt'))
            process = subprocess.Popen(args, stdout=output, stderr=subprocess.STDOUT, env=env)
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
                if host_scripts:
                    def complete_serial_log():
                        path = root / 'trace.txt'
                        value = path.read_text(errors='replace') if path.exists() else ''
                        return value if ('OCP_VIRTUAL_PAUSE_SCRIPT' in value and
                                         'OCP_VIRTUAL_RESUME_SCRIPT' in value) else None
                    serial = until(complete_serial_log, 10)
                    assert serial.count('M118 OCP_VIRTUAL_PAUSE_SCRIPT') == 3
                    assert serial.count('M118 OCP_VIRTUAL_RESUME_SCRIPT') == 3
                    assert 'OCP_VIRTUAL_MISSING_' not in serial
                    if dry_run:
                        for command in serial.splitlines():
                            assert not re.match(r'^M(?:82|83|104|109|140|190|221)(?:\s|$)', command)
                            assert not re.match(r'^G92\s+E', command)
                            assert not (re.match(r'^G(?:0|1|2|3)(?:\s|$)', command) and
                                        re.search(r'(?:^|\s)E[-+0-9.]', command))
                            assert not (re.match(r'^M(?:201|203|205)(?:\s|$)', command) and re.search(r'(?:^|\s)E[-+0-9.]', command))
                            assert not (re.match(r'^M204(?:\s|$)', command) and re.search(r'(?:^|\s)R[-+0-9.]', command))
                    resume_checks = []
                    commands = serial.splitlines()
                    indices = [i for i, cmd in enumerate(commands) if cmd == 'M118 OCP_VIRTUAL_RESUME_SCRIPT']
                    for idx, checkpoint in zip(indices, report['checkpoints']):
                        following = commands[idx + 1:idx + 12]
                        xy = next((re.match(r'^G1 X([-+0-9.]+) Y([-+0-9.]+)', cmd) for cmd in following
                                   if re.match(r'^G1 X([-+0-9.]+) Y([-+0-9.]+)', cmd)), None)
                        z = next((re.match(r'^G1 Z([-+0-9.]+)', cmd) for cmd in following
                                  if re.match(r'^G1 Z([-+0-9.]+)', cmd)), None)
                        e = next((re.match(r'^G92 E([-+0-9.]+)', cmd) for cmd in following
                                  if re.match(r'^G92 E([-+0-9.]+)', cmd)), None)
                        feed = next((re.match(r'^G1 F([-+0-9.]+)', cmd) for cmd in following
                                     if re.match(r'^G1 F([-+0-9.]+)', cmd)), None)
                        restored = [float(xy.group(1)), float(xy.group(2))] if xy else None
                        matches = (restored == checkpoint['source_pause_xyz'][:2] and z and feed and
                                   abs(float(z.group(1)) - checkpoint['source_pause_xyz'][2]) < 1e-7 and
                                   abs(float(feed.group(1)) - checkpoint['source_pause_feed']) < 1e-7 and
                                   'G90' in following and (dry_run or ('M83' in following and e and
                                   abs(float(e.group(1)) - checkpoint['source_pause_e']) < 1e-7)))
                        resume_checks.append({'expected_xyz': checkpoint['source_pause_xyz'], 'reported_xy': restored,
                                              'expected_e': checkpoint.get('source_pause_e'),
                                              'reported_e': float(e.group(1)) if e else None,
                                              'expected_feed': checkpoint['source_pause_feed'],
                                              'reported_feed': float(feed.group(1)) if feed else None,
                                              'reported_z': float(z.group(1)) if z else None,
                                              'matches': bool(matches)})
                    if not all(item['matches'] for item in resume_checks):
                        raise RuntimeError('virtual pause coordinates differ from modeled job state: %s' % resume_checks)
                print(json.dumps({'octoprint': octoprint.__version__, 'endpoint': 'VIRTUAL',
                    'checkpoint_order': names, 'paused_file_positions': positions,
                    'resumes': len(positions), 'result': 'PASS',
                'pause_motion_owner': report['pause_motion_owner'],
                'accelerated_virtual_motion_and_heating': accelerated,
                'scope': 'generated commands and test scripts on VIRTUAL; no physical clearance'}))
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
