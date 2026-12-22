"""Disposable OctoPrint VIRTUAL-only admission and queue instrumentation spike."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import octoprint
from barrier_candidate import BarrierIdentity, CandidateGuard


def request(port, path, payload=None):
    headers = {'X-Api-Key': 'A' * 32, 'Content-Type': 'application/json'}
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request('http://127.0.0.1:%d%s' % (port, path), data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=5) as response:
        data = response.read()
        return json.loads(data) if data else None


def until(test, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = test()
            if result:
                return result
        except (OSError, ValueError, urllib.error.HTTPError):
            pass
        time.sleep(.1)
    raise RuntimeError('timed out waiting for experiment event')


def read_trace(path):
    if not path.exists():
        return []
    records = []
    for line in path.read_text(encoding='utf-8').splitlines():
        try:
            records.append(json.loads(line))
        except ValueError:
            continue  # A hook may currently be appending the last record.
    return records


def seen(trace, phase, value):
    return any(e['phase'] == phase and value in e['data'] for e in read_trace(trace))


with tempfile.TemporaryDirectory(prefix='ocp-spike-') as base:
    root = Path(base)
    (root / 'plugins').mkdir(); (root / 'uploads').mkdir()
    (root / 'scripts' / 'gcode').mkdir(parents=True)
    (root / 'scripts' / 'gcode' / 'afterPrintPaused').write_text('M117 SPK_PAUSE_SCRIPT\n')
    (root / 'scripts' / 'gcode' / 'beforePrintResumed').write_text('M117 SPK_RESUME_SCRIPT\n')
    shutil.copyfile(Path(__file__).with_name('probe_plugin.py'), root / 'plugins' / 'ocp_spike_probe.py')
    (root / 'uploads' / 'directive.gcode').write_text('M117 SPK_DIRECTIVE_PRE\n@OCP_CHECKPOINT insert_1\nM117 SPK_DIRECTIVE_POST\n')
    (root / 'uploads' / 'normal.gcode').write_text('G90\n' + 'G4 P1000\n' * 20 + 'M400\n')
    (root / 'config.yaml').write_text(
        'api:\n  key: ' + 'A' * 32 + '\nserial:\n  autoconnect: false\n  alwaysSendChecksum: true\n'
        'server:\n  firstRun: false\n  onlineCheck:\n    enabled: false\n'
        'plugins:\n  serial_connector:\n    sendChecksum: always\n  virtual_printer:\n    enabled: true\n    throttle: 0.01\n    simulated_errors: []\n'
        '  _disabled:\n  - announcements\n  - pluginmanager\n  - softwareupdate\n  - discovery\n  - tracking\n')
    trace = root / 'trace.jsonl'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    env = dict(os.environ, OCP_SPIKE_TRACE=str(trace))
    args = [sys.executable, '-m', 'octoprint', 'serve', '--basedir', base, '--host', '127.0.0.1', '--port', str(port)]
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        args.append('--iknowwhatimdoing')
    log = root / 'server.log'
    with log.open('w') as output:
        process = subprocess.Popen(args, stdout=output, stderr=subprocess.STDOUT, env=env)
        try:
            until(lambda: 'Listening on http' in log.read_text(errors='replace'), 60)
            if 'OCP Spike Probe' not in log.read_text(errors='replace'):
                raise RuntimeError('temporary probe plugin did not load')
            connection = request(port, '/api/connection')
            assert 'VIRTUAL' in connection['options']['ports']
            request(port, '/api/connection', {'command': 'connect', 'port': 'VIRTUAL', 'baudrate': 115200})
            until(lambda: request(port, '/api/connection')['current']['state'] == 'Operational', 60)

            # B: bounded phase A only. The future phase is not in the request.
            a_commands = ['M117 SPK_A_%03d' % i for i in range(80)] + ['M400', 'M118 SPK_BOUNDARY_A']
            request(port, '/api/printer/command', {'commands': a_commands})
            request(port, '/api/printer/command', {'commands': ['M117 SPK_COMPETING']})
            until(lambda: seen(trace, 'received', 'SPK_BOUNDARY_A'), 60)
            before_release = read_trace(trace)
            assert not any('SPK_B_' in item['data'] for item in before_release)
            # A separate API client can still send commands while phase B is withheld.
            request(port, '/api/printer/command', {'commands': ['M105', 'M117 SPK_EXTERNAL', 'M117 SPK_TRIGGER_PLUGIN']})
            until(lambda: seen(trace, 'sent', 'SPK_EXTERNAL'))
            until(lambda: seen(trace, 'sent', 'SPK_PLUGIN_COMMAND'))
            # C: exercise the documented queuing-hook suppression on an exact test marker only.
            request(port, '/api/printer/command', {'commands': ['M117 SPK_C_DENY', 'M117 SPK_C_ALLOW']})
            until(lambda: seen(trace, 'sent', 'SPK_C_ALLOW'))
            assert seen(trace, 'experiment_suppressed', 'SPK_C_DENY')
            assert not seen(trace, 'sent', 'SPK_C_DENY')
            request(port, '/api/printer/command', {'commands': ['M117 SPK_B_000', 'M400', 'M118 SPK_BOUNDARY_B']})
            until(lambda: seen(trace, 'received', 'SPK_BOUNDARY_B'))

            # M400/M118 candidate: an untrusted API client first forges the exact future token.
            identity = BarrierIdentity.create('sim-session', 'sim-job', 'insert_1', 1, 1)
            guard = CandidateGuard(identity.session, identity.job, identity.generation)
            guard.arm(identity)
            request(port, '/api/printer/command', {'commands': ['M118 ' + identity.token]})
            until(lambda: seen(trace, 'received', identity.token))
            forged_before = guard.receive(identity.token, 1, ownership_proven=False, ordering_proven=False)
            assert forged_before == 'OUT_OF_ORDER'
            # Separate API submissions represent an external query between drain and marker.
            checkpoint_start = time.monotonic_ns()
            request(port, '/api/printer/command', {'commands': ['M400']})
            request(port, '/api/printer/command', {'commands': ['M105']})
            request(port, '/api/printer/command', {'commands': ['M118 ' + identity.token]})
            until(lambda: sum(e['phase'] == 'received' and e['data'].strip() == identity.token for e in read_trace(trace)) >= 2)
            candidate_events = sorted((e for e in read_trace(trace) if e['ns'] >= checkpoint_start), key=lambda e: e['ns'])
            drain_sent = next(i for i, e in enumerate(candidate_events) if e['phase'] == 'sent' and e['data'] == 'M400')
            marker_sent = next(i for i, e in enumerate(candidate_events) if e['phase'] == 'sent' and e['data'] == 'M118 ' + identity.token)
            assert drain_sent < marker_sent
            query_between = any(e['phase'] == 'sent' and e['data'] == 'M105' for e in candidate_events[drain_sent + 1:marker_sent])
            assert query_between
            guard.observe_sent('M400'); guard.observe_sent('M118 ' + identity.token)
            matching_without_ownership = guard.receive(identity.token, 1, ownership_proven=False, ordering_proven=False)
            assert matching_without_ownership == 'UNPROVEN_OWNERSHIP_OR_ORDER'
            # A second client can emit the exact same line after the apparent marker.
            request(port, '/api/printer/command', {'commands': ['M118 ' + identity.token]})
            until(lambda: sum(e['phase'] == 'received' and e['data'].strip() == identity.token for e in read_trace(trace)) >= 3)
            matching_duplicate = guard.receive(identity.token, 1, ownership_proven=False, ordering_proven=False)
            echoes_before_resend = sum(e['phase'] == 'received' and e['data'].strip() == identity.token for e in read_trace(trace))
            request(port, '/api/printer/command', {'commands': ['!!DEBUG:trigger_resend_lineno', 'M117 SPK_BARRIER_RESEND', 'M400', 'M118 SPK_BARRIER_RESEND_DONE']})
            until(lambda: seen(trace, 'received', 'SPK_BARRIER_RESEND_DONE'), 25)
            echoes_after_resend = sum(e['phase'] == 'received' and e['data'].strip() == identity.token for e in read_trace(trace))
            guard.invalidate()
            stale_after_disconnect = guard.receive(identity.token, 1, ownership_proven=True, ordering_proven=True)
            assert stale_after_disconnect == 'STALE_OR_UNEXPECTED'
            # Put a resend immediately after M400 to see whether the drain itself is replayed.
            m400_replay_start = time.monotonic_ns()
            request(port, '/api/printer/command', {'commands': ['M400', '!!DEBUG:trigger_resend_lineno',
                                                               'M118 ' + identity.token, 'M118 SPK_M400_RESEND_DONE']})
            until(lambda: seen(trace, 'received', 'SPK_M400_RESEND_DONE'), 25)
            m400_sent_count = sum(e['phase'] == 'sent' and e['data'] == 'M400' and e['ns'] >= m400_replay_start
                                  for e in read_trace(trace))

            # Logical cancellation cannot remove an already admitted marker from the host.
            cancelled = BarrierIdentity.create('sim-session-cancel', 'sim-job', 'insert_2', 1, 1)
            cancelled_guard = CandidateGuard(cancelled.session, cancelled.job, cancelled.generation)
            cancelled_guard.arm(cancelled)
            request(port, '/api/printer/command', {'commands': ['!!DEBUG:sleep_after_next M400 2', 'M400', 'M118 ' + cancelled.token]})
            cancelled_guard.invalidate()
            until(lambda: seen(trace, 'received', cancelled.token), 20)
            cancelled_response = cancelled_guard.receive(cancelled.token, 1, ownership_proven=True, ordering_proven=True)
            assert cancelled_response == 'STALE_OR_UNEXPECTED'

            # A: directives alone do not hold the following line.
            request(port, '/api/files/local/directive.gcode', {'command': 'select', 'print': True})
            until(lambda: seen(trace, 'sent', 'SPK_DIRECTIVE_POST'))
            directive_seen = seen(trace, 'at_queuing', 'OCP_CHECKPOINT')
            until(lambda: request(port, '/api/job')['state'] == 'Operational')

            # Ordinary job scripts and cancellation; the probe observes without rewriting.
            request(port, '/api/files/local/normal.gcode', {'command': 'select', 'print': True})
            until(lambda: request(port, '/api/job')['state'] == 'Printing')
            request(port, '/api/job', {'command': 'pause', 'action': 'pause'})
            until(lambda: request(port, '/api/job')['state'] == 'Paused')
            until(lambda: seen(trace, 'sent', 'SPK_PAUSE_SCRIPT'))
            request(port, '/api/job', {'command': 'pause', 'action': 'resume'})
            until(lambda: request(port, '/api/job')['state'] == 'Printing')
            until(lambda: seen(trace, 'sent', 'SPK_RESUME_SCRIPT'))
            request(port, '/api/job', {'command': 'cancel'})
            until(lambda: request(port, '/api/job')['state'] == 'Operational')

            # The virtual-only debug commands deliberately simulate resend and disconnection.
            request(port, '/api/printer/command', {'commands': ['!!DEBUG:sleep_after_next M400 2', 'M400', 'M118 SPK_DELAY_DONE']})
            until(lambda: seen(trace, 'received', 'SPK_DELAY_DONE'), 20)
            request(port, '/api/printer/command', {'commands': ['!!DEBUG:trigger_resend_lineno', 'M117 SPK_RESEND_TEST', 'M400', 'M118 SPK_RESEND_DONE']})
            until(lambda: seen(trace, 'received', 'SPK_RESEND_DONE'), 25)
            resend_observed = any(re.search(r'(?:resend\s*:|^\s*rs\s)', e['data'], re.IGNORECASE)
                                  for e in read_trace(trace) if e['phase'] == 'received')
            # M118 can also emit a plain 'ok'; do not treat it as a barrier identity.
            request(port, '/api/printer/command', {'commands': ['M118 ok', 'M117 SPK_UNRELATED_OK', 'M400', 'M118 SPK_UNRELATED_OK_DONE']})
            until(lambda: seen(trace, 'received', 'SPK_UNRELATED_OK_DONE'), 25)
            request(port, '/api/printer/command', {'commands': ['!!DEBUG:drop_connection']})
            until(lambda: request(port, '/api/connection')['current']['state'].lower().startswith(('closed', 'offline', 'error')), 20)
            request(port, '/api/connection', {'command': 'connect', 'port': 'VIRTUAL', 'baudrate': 115200})
            until(lambda: request(port, '/api/connection')['current']['state'] == 'Operational', 60)
            request(port, '/api/printer/command', {'commands': ['M112']})
            until(lambda: 'Force-sending M112' in log.read_text(errors='replace'), 15)
            until(lambda: request(port, '/api/connection')['current']['state'].lower().startswith(('closed', 'offline', 'error')), 20)

            events = read_trace(trace)
            sent_a = [e for e in events if e['phase'] == 'sent' and 'SPK_A_' in e['data']]
            queued_a = [e for e in events if e['phase'] == 'queued' and 'SPK_A_' in e['data']]
            assert len(sent_a) == 80, 'phase A not completely observed'
            durations = [(sent_a[i]['ns'] - sent_a[i - 1]['ns']) / 1e6 for i in range(1, len(sent_a))]
            elapsed = (sent_a[-1]['ns'] - sent_a[0]['ns']) / 1e9
            resend_sends = [e for e in events if e['phase'] == 'sent' and 'SPK_RESEND_TEST' in e['data']]
            delay_echoes = [e for e in events if e['phase'] == 'received' and e['data'].strip() == 'SPK_DELAY_DONE']
            count, peak = 0, 0
            for event in sorted(queued_a + sent_a, key=lambda e: e['ns']):
                count += 1 if event['phase'] == 'queued' else -1
                peak = max(peak, count)
            summary = {'octoprint': octoprint.__version__, 'virtual_only': True,
                       'phase_a_commands': len(sent_a), 'queued_hook_count': len(queued_a),
                       'sent_rate_per_second': round((len(sent_a) - 1) / elapsed, 2) if elapsed else None,
                       'max_sent_gap_ms': round(max(durations), 2), 'estimated_peak_queued_a': peak,
                       'no_phase_b_before_explicit_submission': True,
                       'external_api_command_sent_during_boundary': seen(trace, 'sent', 'SPK_EXTERNAL'),
                       'other_plugin_command_sent_during_boundary': seen(trace, 'sent', 'SPK_PLUGIN_COMMAND'),
                       'hybrid_test_marker_suppressed': seen(trace, 'experiment_suppressed', 'SPK_C_DENY'),
                       'hybrid_allowed_marker_sent': seen(trace, 'sent', 'SPK_C_ALLOW'),
                       'competing_api_command_sent': seen(trace, 'sent', 'SPK_COMPETING'),
                       'marker_echo_received': seen(trace, 'received', 'SPK_BOUNDARY_A'),
                       'directive_observed': directive_seen,
                       'post_directive_sent_without_gate': seen(trace, 'sent', 'SPK_DIRECTIVE_POST'),
                       'pause_script_sent': seen(trace, 'sent', 'SPK_PAUSE_SCRIPT'),
                       'resume_script_sent': seen(trace, 'sent', 'SPK_RESUME_SCRIPT'),
                       'ordinary_pause_resume_cancel_passed': True,
                       'virtual_resend_requested': resend_observed,
                       'virtual_resend_sequence_completed': seen(trace, 'received', 'SPK_RESEND_DONE'),
                       'resend_sent_hook_count': len(resend_sends),
                       'resend_has_untagged_sent_event': any(not e['tags'] for e in resend_sends),
                       'virtual_delayed_barrier_sequence_completed': seen(trace, 'received', 'SPK_DELAY_DONE'),
                       'delayed_marker_echo_count': len(delay_echoes),
                       'previous_marker_replayed_after_resend': len(delay_echoes) > 1,
                       'forged_matching_marker_before_drain': forged_before,
                       'external_status_query_between_barrier_commands': query_between,
                       'candidate_context': {'session': identity.session, 'job': identity.job,
                                             'checkpoint': identity.checkpoint, 'sequence': identity.sequence,
                                             'generation': identity.generation, 'token': identity.token},
                       'matching_marker_without_ownership': matching_without_ownership,
                       'duplicate_matching_marker_without_ownership': matching_duplicate,
                       'identified_marker_echoes_before_resend': echoes_before_resend,
                       'identified_marker_echoes_after_resend': echoes_after_resend,
                       'identified_marker_replayed_by_resend': echoes_after_resend > echoes_before_resend,
                       'm400_sent_count_during_targeted_resend': m400_sent_count,
                       'stale_marker_after_generation_change': stale_after_disconnect,
                       'cancelled_marker_arrived_but_rejected': cancelled_response,
                       'emergency_force_send_logged': 'Force-sending M112' in log.read_text(errors='replace'),
                       'emergency_seen_sent_hook': seen(trace, 'sent', 'M112'),
                       'virtual_disconnected': True,
                       'virtual_link_drop_and_reconnect': True,
                       'tags_on_a': sorted({tag for e in queued_a for tag in e['tags']}),
                       'trace_caveat': 'test hooks synchronously append to a local file; results are not production benchmarks'}
            # Keep only synthetic experiment records and normalize times for portable traces.
            relevant = [e for e in events if 'SPK_' in e['data'] or 'OCP_BARRIER_' in e['data'] or e['data'].strip() in ('M400', 'M118 ok', 'M105') or 'M112' in e['data'] or '!!DEBUG:' in e['data'] or e['phase'].startswith('at_') or
                        (e['phase'] == 'received' and (e['data'].lower().startswith(('ok', 'rs ', 'error')) or 'resend' in e['data'].lower()))]
            relevant.sort(key=lambda e: e['ns'])
            start = relevant[0]['ns'] if relevant else 0
            for e in relevant:
                e['ms'] = round((e.pop('ns') - start) / 1e6, 3)
            result = {'summary': summary, 'trace': relevant}
            if len(sys.argv) > 1:
                Path(sys.argv[1]).write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
            print(json.dumps(summary, sort_keys=True))
        except Exception:
            print(log.read_text(errors='replace')[-10000:], file=sys.stderr)
            raise
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait()
