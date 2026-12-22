"""Exercise native @cancel for unavailable pause data on VIRTUAL only."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import octoprint
from virtual_unified import request, until


def main(mode, script_path):
    if mode not in ('pause', 'resume'):
        raise ValueError('expected pause or resume')
    template = Path(script_path).read_text()
    assert '{% if false %}' in template and '@cancel' in template
    # Override only the virtual test context to exercise an unavailable position.
    template = '{% set pause_position = {"x": none, "y": none, "z": none, "e": none, "f": none} %}\n' + template.replace('{% if false %}', '{% if true %}', 1)
    with tempfile.TemporaryDirectory(prefix='ocp-cancel-guard-') as base:
        root=Path(base); (root/'uploads').mkdir(); (root/'plugins').mkdir(); scripts=root/'scripts'/'gcode';scripts.mkdir(parents=True)
        (root/'uploads'/'guard.gcode').write_text('G90\nG1 Z1 F600\nM118 BEFORE_GUARD\n@pause\nM118 AFTER_GUARD\nG4 P1000\n')
        (scripts/'afterPrintPaused').write_text(template if mode=='pause' else 'M118 VALID_PAUSE\n')
        (scripts/'beforePrintResumed').write_text(template if mode=='resume' else '')
        (scripts/'afterPrintCancelled').write_text('M118 CANCEL_SCRIPT\n')
        (root/'plugins'/'ocp_cancel_observer.py').write_text('''import os
def record(value):
    with open(os.environ["OCP_CANCEL_TRACE"], "a", encoding="utf-8") as f: f.write(value + "\\n")
def sent(comm, phase, cmd, cmd_type, gcode, *args, **kwargs): record("SENT:" + str(cmd))
def at(comm, phase, command, parameters, *args, **kwargs): record("AT:" + str(command).lower())
__plugin_name__ = "OCP Cancel Observer"
__plugin_pythoncompat__ = ">=3.9,<4"
__plugin_hooks__ = {"octoprint.comm.protocol.gcode.sent": sent, "octoprint.comm.protocol.atcommand.queuing": at}
''')
        (root/'config.yaml').write_text('api:\n  key: '+'A'*32+'\nserial:\n  autoconnect: false\nserver:\n  firstRun: false\n  onlineCheck:\n    enabled: false\nplugins:\n  virtual_printer:\n    enabled: true\n    simulated_errors: []\n  _disabled:\n  - announcements\n  - pluginmanager\n  - softwareupdate\n  - discovery\n  - tracking\n')
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        log=root/'server.log'; trace=root/'trace.txt'; env=dict(os.environ,OCP_CANCEL_TRACE=str(trace))
        args=[sys.executable,'-m','octoprint','serve','--basedir',base,'--host','127.0.0.1','--port',str(port)]
        if hasattr(os,'geteuid') and os.geteuid()==0:args.append('--iknowwhatimdoing')
        with log.open('w') as stream:
            process=subprocess.Popen(args,stdout=stream,stderr=subprocess.STDOUT,env=env)
            try:
                until(lambda:'Listening on http' in log.read_text(errors='replace'),60)
                assert 'VIRTUAL' in request(port,'/api/connection')['options']['ports']
                request(port,'/api/connection',{'command':'connect','port':'VIRTUAL','baudrate':115200})
                until(lambda:request(port,'/api/connection')['current']['state']=='Operational',60)
                request(port,'/api/files/local/guard.gcode',{'command':'select','print':True})
                if mode=='resume':
                    until(lambda:request(port,'/api/job')['state']=='Paused',60)
                    request(port,'/api/job',{'command':'pause','action':'resume'})
                until(lambda:trace.exists() and 'AT:cancel' in trace.read_text(errors='replace'),60)
                until(lambda:request(port,'/api/job')['state']=='Operational',60)
                time.sleep(1)
                events=trace.read_text(errors='replace').splitlines()
                leaked=any('SENT:M118 AFTER_GUARD' in x for x in events)
                assert not leaked, 'post-checkpoint command was sent despite cancel'
                print(json.dumps({'octoprint':octoprint.__version__,'endpoint':'VIRTUAL','case':mode,
                      'simulated_missing_pause_position':True,'cancel_atcommand_seen':True,
                      'post_checkpoint_command_sent':leaked,'final_state':'Operational','result':'PASS',
                      'scope':'one forced missing-data case, controlled cancellation script, no physical safety proof'}))
            except Exception:
                print(log.read_text(errors='replace')[-6000:],file=sys.stderr)
                if trace.exists():print(trace.read_text(errors='replace')[-2000:],file=sys.stderr)
                raise
            finally:
                process.terminate()
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill();process.wait()


if __name__=='__main__':main(sys.argv[1],sys.argv[2])
