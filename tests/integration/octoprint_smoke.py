"""Run in a disposable OctoPrint environment; no printer is connected."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import octoprint

with tempfile.TemporaryDirectory(prefix='ocp-smoke-') as base:
    config = Path(base) / 'config.yaml'
    config.write_text('serial:\n  autoconnect: false\nserver:\n  onlineCheck:\n    enabled: false\n'
                      'plugins:\n  _disabled:\n  - announcements\n  - pluginmanager\n'
                      '  - softwareupdate\n  - discovery\n  - tracking\n', encoding='utf-8')
    settings = octoprint.init_settings(base, None)
    manager = octoprint.init_pluginsystem(settings)
    info = manager.get_plugin_info('continuous_printing')
    if info is None or not info.enabled:
        raise RuntimeError('Continuous Printing plugin is not discovered and enabled')
    print('Plugin discovered:', info)
    log = Path(base) / 'server.log'
    args = [sys.executable, '-m', 'octoprint', 'serve', '--basedir', base,
            '--host', '127.0.0.1', '--port', '18927']
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        args.append('--iknowwhatimdoing')
    with log.open('w') as output:
        process = subprocess.Popen(args, stdout=output, stderr=subprocess.STDOUT)
        try:
            for _ in range(120):
                time.sleep(0.5)
                content = log.read_text(encoding='utf-8', errors='replace')
                if 'Listening on http' in content:
                    break
                if process.poll() is not None:
                    raise RuntimeError('OctoPrint exited during startup:\n' + content[-10000:])
            else:
                raise RuntimeError('OctoPrint did not start:\n' + content[-10000:])
            if 'Starting in SAFE MODE' in content or 'Continuous Printing (0.0.5.dev0)' not in content:
                raise RuntimeError('Plugin absent or OctoPrint entered safe mode:\n' + content[-10000:])
            print('OctoPrint listening with plugin enabled')
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
