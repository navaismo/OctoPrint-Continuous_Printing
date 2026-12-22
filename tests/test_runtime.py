"""Simulation regression: no OctoPrint or physical printer connection."""
import json
import tempfile
import threading
import unittest
from unittest.mock import patch
from dataclasses import replace
from pathlib import Path

from test_core import PROFILE, segments
from octoprint_continuous_printing.core.compiler import compile_job
from octoprint_continuous_printing.core.conditional import build_job
from octoprint_continuous_printing.runtime.contracts import (ManualTransport, RuntimeErrorState, ThermalPolicy,
    TransportRequest, inspect_conditional_job)
from octoprint_continuous_printing.runtime.coordinator import RuntimeRegistry, SimulationCoordinator
from octoprint_continuous_printing.runtime.journal import Journal
from octoprint_continuous_printing.runtime.simulation import FakeHost, SimulationError
from test_real_sources import ROOT, EXPECTED


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.cancel_active)
        self.policy = ThermalPolicy(printing_c=200, standby_c=150, bed_c=60, retain_bed=True,
                                    max_wait_seconds=50, stepper_timeout_seconds=40)

    def cancel_active(self):
        active = RuntimeRegistry().active
        if active is not None and active.lifecycle not in ('COMPLETE', 'CANCELLED', 'FAULT', 'RECOVERY_REQUIRED'):
            active.cancel()

    def coordinator(self, count=2, capacity=2):
        original = segments()
        if count == 2:
            segs = original
        else:
            segs = [replace(original[0], advance_after_mm=100), replace(original[1], advance_after_mm=100), original[1]]
        artifact, manifest, _ = compile_job(PROFILE, segs)
        paths = {'s%d' % (i + 1): seg.path for i, seg in enumerate(segs)}
        host = FakeHost(capacity)
        journal = Journal(Path(self.tmp.name) / ('journal-%s.json' % count))
        return RuntimeRegistry().create('job', artifact, manifest, paths, host, journal, self.policy)

    def advance_to_gate(self, c):
        for _ in range(1000):
            if c.lifecycle in ('PREPARING', 'PRINTING', 'DRAINING', 'FINALIZING'):
                c.pump()
            c.host.transmit_one()
            c.host.complete_one()
            if c.lifecycle == 'DRAINING' and c._barrier is not None and c.host.barrier_complete(c._barrier):
                c.barrier_acknowledged(c._barrier, c.last_time + 1)
            if c.lifecycle in ('WAITING', 'COMPLETE'):
                return
        self.fail('simulation did not reach a gate')

    def confirm_and_restore(self, c):
        checkpoint = c.checkpoint
        c.confirm('job', checkpoint, True, True, True, c.last_time + 1)
        self.assertEqual(c.lifecycle, 'CONFIRMING')
        with self.assertRaises(RuntimeErrorState):
            c.pump()
        c.begin_restoration(c.last_time + 1)
        c.complete_restoration(True, True, True, c.last_time + 1)

    def test_two_and_three_segment_manufacturing_cycle(self):
        for count in (2, 3):
            with self.subTest(count=count):
                c = self.coordinator(count)
                c.start()
                while c.lifecycle != 'COMPLETE':
                    self.advance_to_gate(c)
                    if c.lifecycle == 'WAITING':
                        self.assertFalse(c.host.host_queue)
                        self.assertFalse(c.host.firmware_queue)
                        before = list(c.host.transmitted)
                        with self.assertRaises(RuntimeErrorState):
                            c.pump()
                        with self.assertRaises(SimulationError):
                            c.host.enqueue('command', 'G1 X200', c._permit)
                        self.assertEqual(before, c.host.transmitted)
                        self.confirm_and_restore(c)
                phases = [e['phase'] for e in c.events if e['type'] == 'manufacturing_phase_changed']
                for phase in ('ALIGNMENT', 'BASE_PRINTING', 'MATERIAL_INSERTION', 'OVERPRINTING'):
                    self.assertEqual(phases.count(phase), count)
                self.assertEqual(phases.count('FABRIC_REPOSITIONING'), count - 1)
                self.assertEqual(phases.count('INITIALIZATION'), 1)
                self.assertEqual(phases.count('FINALIZATION'), 1)
                cmds = [p.payload for p in c.host.completed if p.kind == 'command']
                self.assertEqual(cmds.count('G28'), 1)
                self.assertEqual(cmds.count('M104 S0'), 1)
                self.assertEqual(cmds.count('M140 S0'), 1)
                self.assertEqual(len([e for e in c.events if e['type'] == 'checkpoint_ready']), count * 2 - 1)
                self.assertEqual(c.events[-1]['type'], 'job_completed')
                self.assertFalse(c.status()['live_execution_eligible'])
                self.assertEqual(c.journal.read()['events'], c.events)

    def test_barrier_resend_pressure_and_confirmation_race(self):
        c = self.coordinator(capacity=1)
        c.start()
        while c.lifecycle != 'DRAINING' or c._barrier is None:
            c.pump()
            if c.lifecycle != 'DRAINING' or c._barrier is None:
                c.host.transmit_one()
                c.host.complete_one()
        with self.assertRaises(RuntimeErrorState):
            c.barrier_acknowledged(c._barrier, 10)
        while not c.host.firmware_queue:
            c.host.transmit_one()
        target = c.host.firmware_queue[0].sequence
        c.host.request_resend(target)
        self.assertIsNone(c.host.complete_one())
        with self.assertRaises(RuntimeErrorState):
            c.barrier_acknowledged(c._barrier, 10)
        c.host.resolve_resend(target)
        self.advance_to_gate(c)
        with self.assertRaises(RuntimeErrorState):
            c.confirm('wrong', c.checkpoint, True, True, True, 11)
        with self.assertRaises(RuntimeErrorState):
            c.confirm('job', c.checkpoint, False, True, True, 11)
        outcomes = []
        def confirm():
            try:
                c.confirm('job', c.checkpoint, True, True, True, 11)
                outcomes.append('accepted')
            except RuntimeErrorState:
                outcomes.append('rejected')
        a, b = threading.Thread(target=confirm), threading.Thread(target=confirm)
        a.start(); b.start(); a.join(); b.join()
        self.assertCountEqual(outcomes, ['accepted', 'rejected'])
        self.assertEqual(c.lifecycle, 'CONFIRMING')
        self.assertEqual(len([e for e in c.events if e['type'] == 'confirmation_received']), 1)

    def test_timeout_fault_disconnect_and_recovery(self):
        for action in ('timeout', 'stepper', 'thermal', 'disconnect', 'cancel'):
            with self.subTest(action=action):
                c = self.coordinator()
                c.start(); self.advance_to_gate(c)
                if action == 'timeout': c.tick(60)
                elif action == 'stepper': c.tick(50)
                elif action == 'thermal': c.fault('thermal_fault')
                elif action == 'disconnect': c.disconnect()
                else: c.cancel()
                self.assertIn(c.lifecycle, ('FAULT', 'RECOVERY_REQUIRED', 'CANCELLED'))
                self.assertTrue(c.host.closed)
                with self.assertRaises(RuntimeErrorState):
                    c.confirm('job', c.checkpoint, True, True, True, 12)
                with self.assertRaises(RuntimeErrorState):
                    RuntimeRegistry().create('job', c._artifact, c._manifest, c._source_paths,
                                          FakeHost(), c.journal, self.policy)
                c.journal.path.unlink()

    def test_confirmation_cannot_bypass_timeout_or_failed_restoration(self):
        c = self.coordinator(); c.start(); self.advance_to_gate(c)
        with self.assertRaises(RuntimeErrorState):
            c.confirm('job', c.checkpoint, True, True, True, 60)
        self.assertEqual(c.lifecycle, 'FAULT')
        c.journal.path.unlink()
        c = self.coordinator(); c.start(); self.advance_to_gate(c)
        c.confirm('job', c.checkpoint, True, True, True, 11)
        c.begin_restoration(c.last_time + 1)
        with self.assertRaises(RuntimeErrorState):
            c.complete_restoration(True, False, True, c.last_time + 1)
        self.assertEqual(c.lifecycle, 'FAULT')

    def test_manual_pause_drains_and_requires_restoration(self):
        c = self.coordinator(capacity=1); c.start()
        while c.lifecycle != 'PRINTING':
            c.pump(); c.host.transmit_one(); c.host.complete_one()
        c.pause()
        self.advance_to_gate(c)
        self.assertEqual(c.checkpoint, 'pause_1')
        self.assertIsNone(c.transport)
        self.confirm_and_restore(c)
        self.advance_to_gate(c)
        self.assertEqual(c.checkpoint, 'insert_1')

    def test_transport_registry_and_isolation(self):
        request = TransportRequest('reposition_1', 'reposition', None, 'align', 'clear', False)
        t = ManualTransport(request)
        with self.assertRaises(RuntimeErrorState): t.confirm('wrong', True, True, True)
        t.confirm('reposition_1', True, True, True)
        with self.assertRaises(RuntimeErrorState): t.confirm('reposition_1', True, True, True)
        c = self.coordinator()
        with self.assertRaises(RuntimeErrorState): c.start('LIVE')
        c.start()
        registry = RuntimeRegistry()
        self.assertIs(registry.active, c)
        with self.assertRaises(RuntimeErrorState): RuntimeRegistry().create()
        from octoprint_continuous_printing import __dict__ as plugin
        self.assertNotIn('__plugin_hooks__', plugin)
        self.assertNotIn('__plugin_implementation__', plugin)
        self.assertNotIn('@OCP_CHECKPOINT', '\n'.join(p.payload for p in c.host.transmitted))

    def test_journal_tampering(self):
        c = self.coordinator()
        data = c.journal.read()
        data['events'][0]['sequence'] = 4
        c.journal.path.write_text(json.dumps(data))
        with self.assertRaises(ValueError): c.journal.read()

    def test_restart_marks_recovery_without_resuming(self):
        c = self.coordinator(); c.start()
        state = c.journal.mark_recovery_required()
        self.assertEqual(state['lifecycle'], 'RECOVERY_REQUIRED')
        self.assertFalse(state['position_confident'])
        self.assertEqual(c.journal.read()['events'][-1]['type'], 'recovery_required')
        c.lifecycle = 'RECOVERY_REQUIRED'

    def test_changed_state_and_unknown_warning_fail_closed(self):
        c = self.coordinator(); c.start(); self.advance_to_gate(c)
        c.confirm('job', c.checkpoint, True, True, True, c.last_time + 1)
        c.begin_restoration(c.last_time + 1)
        c.host.state.xyz = (1, 2, 3)
        with self.assertRaises(RuntimeErrorState):
            c.complete_restoration(True, True, True, c.last_time + 1)
        self.assertEqual(c.lifecycle, 'FAULT')
        c.journal.path.unlink()
        c = self.coordinator(); c.start()
        c.handle_warning('G17', 'unknown_command_fixed_xy')
        self.assertEqual(c.lifecycle, 'FAULT')  # The synthetic profile does not establish fixed XY.

    def test_abstract_restoration_reconciles_known_modes_and_temperature(self):
        c = self.coordinator(); c.start(); self.advance_to_gate(c)
        before = c._saved_state.copy()
        self.assertEqual(c.host.state.hotend, 150)
        c.host.state.xyz_absolute = not before.xyz_absolute
        c.host.state.feed = 999
        self.confirm_and_restore(c)
        self.assertEqual(c.host.state, before)
        self.assertTrue({'xyz_absolute', 'feed', 'hotend'} <= set(c.reconciliation_steps))

    def test_restoration_commands_and_barrier_keep_print_gate_closed(self):
        c = self.coordinator(); c.start(); self.advance_to_gate(c)
        c.confirm('job', c.checkpoint, True, True, True, c.last_time + 1)
        c.begin_restoration(c.last_time + 1)
        with self.assertRaises(SimulationError):
            c.host.enqueue('command', 'G1 X99', c._permit)
        c.complete_restoration(True, True, True, c.last_time + 1)
        packets = c.host.completed
        restoration = [p for p in packets if p.kind == 'restoration']
        self.assertEqual([p.payload for p in restoration], ['M104 S200'])
        self.assertEqual(packets[-1].kind, 'barrier')
        self.assertTrue(packets[-1].payload.startswith('restore:'))
        self.assertEqual(c.lifecycle, 'PRINTING')

    def test_interrupted_restoration_faults_without_releasing_gate(self):
        c = self.coordinator(); c.start(); self.advance_to_gate(c)
        c.confirm('job', c.checkpoint, True, True, True, c.last_time + 1)
        c.begin_restoration(c.last_time + 1)
        with patch.object(c.host, 'complete_one', return_value=None):
            with self.assertRaises(RuntimeErrorState):
                c.complete_restoration(True, True, True, c.last_time + 1)
        self.assertEqual(c.lifecycle, 'FAULT')
        self.assertTrue(c.host.closed)
        self.assertNotIn('printing_resumed', [e['type'] for e in c.events])

    def test_async_restoration_rejects_early_ack_and_cancel_mid_command(self):
        c = self.coordinator(); c.start(); self.advance_to_gate(c)
        c.confirm('job', c.checkpoint, True, True, True, c.last_time + 1)
        c.begin_restoration(c.last_time + 1)
        c.prepare_restoration(True, False, True, c.last_time + 1)
        sequence = c.pump_restoration(c.last_time + 1)
        self.assertIsNotNone(sequence)
        with self.assertRaises(RuntimeErrorState):
            c.acknowledge_restoration(sequence, c.last_time + 1, True)
        with self.assertRaises(SimulationError):
            c.host.enqueue('command', 'G1 X99', c._permit)
        c.host.transmit_one()
        c.host.request_resend(sequence)
        self.assertIsNone(c.host.complete_one())
        c.cancel()
        self.assertEqual(c.lifecycle, 'CANCELLED')
        self.assertFalse(c.host.host_queue)
        self.assertFalse(c.host.firmware_queue)
        self.assertNotIn('printing_resumed', [e['type'] for e in c.events])

    def test_async_restoration_waits_for_command_and_final_barrier(self):
        c = self.coordinator(); c.start(); self.advance_to_gate(c)
        c.confirm('job', c.checkpoint, True, True, True, c.last_time + 1)
        c.begin_restoration(c.last_time + 1)
        c.prepare_restoration(True, False, True, c.last_time + 1)
        sequence = c.pump_restoration(c.last_time + 1)
        c.host.transmit_one(); c.host.request_resend(sequence)
        self.assertIsNone(c.host.complete_one())
        with self.assertRaises(RuntimeErrorState):
            c.acknowledge_restoration(sequence, c.last_time + 1, False)
        c.host.resolve_resend(sequence); c.host.complete_one()
        c.acknowledge_restoration(sequence, c.last_time + 1, False)
        barrier = c.pump_restoration(c.last_time + 1)
        with self.assertRaises(RuntimeErrorState):
            c.acknowledge_restoration(barrier, c.last_time + 1, True)
        self.assertEqual(c.lifecycle, 'RESTORING')
        c.host.transmit_one(); c.host.complete_one()
        c.acknowledge_restoration(barrier, c.last_time + 1, True)
        self.assertEqual(c.lifecycle, 'PRINTING')

    def test_cancel_in_each_active_phase(self):
        for target in ('PREPARING', 'PRINTING', 'DRAINING', 'WAITING', 'CONFIRMING', 'RESTORING'):
            with self.subTest(target=target):
                c = self.coordinator(capacity=1); c.start()
                if target in ('PRINTING', 'DRAINING'):
                    while c.lifecycle != target:
                        c.pump(); c.host.transmit_one(); c.host.complete_one()
                elif target in ('WAITING', 'CONFIRMING', 'RESTORING'):
                    self.advance_to_gate(c)
                    if target in ('CONFIRMING', 'RESTORING'):
                        c.confirm('job', c.checkpoint, True, True, True, c.last_time + 1)
                    if target == 'RESTORING':
                        c.begin_restoration(c.last_time + 1)
                c.cancel()
                self.assertEqual(c.lifecycle, 'CANCELLED')
                self.assertFalse(c.host.host_queue)
                self.assertFalse(c.host.firmware_queue)
                with self.assertRaises(SimulationError): c.host.transmit_one()
                c.journal.path.unlink()

    def test_timeout_during_restoration_does_not_resume(self):
        c = self.coordinator(); c.start(); self.advance_to_gate(c)
        c.confirm('job', c.checkpoint, True, True, True, c.last_time + 1)
        c.begin_restoration(c.last_time + 1)
        with self.assertRaises(RuntimeErrorState):
            c.complete_restoration(True, True, True, 100)
        self.assertEqual(c.lifecycle, 'FAULT')
        self.assertNotIn('printing_resumed', [e['type'] for e in c.events])

    def test_forged_checkpoint_directive_cannot_activate_runtime(self):
        artifact, manifest, _ = compile_job(PROFILE, segments())
        artifact = artifact.replace(b'; OCP SEGMENT 1\n', b'@OCP_CHECKPOINT insert_1\n; OCP SEGMENT 1\n')
        import hashlib
        manifest['compiled']['sha256'] = hashlib.sha256(artifact).hexdigest()
        for checkpoint in manifest['checkpoints']:
            checkpoint['after_output_line'] += 1
        paths = {'s%d' % (i + 1): seg.path for i, seg in enumerate(segments())}
        with self.assertRaisesRegex(RuntimeErrorState, 'host directives'):
            RuntimeRegistry().create('job', artifact, manifest, paths, FakeHost(),
                                     Journal(Path(self.tmp.name) / 'forged.json'), self.policy)

    @unittest.skipUnless(all((ROOT / n).is_file() for n in EXPECTED), 'local real sources unavailable')
    def test_real_conditional_job_stays_ineligible(self):
        paths = [ROOT / name for name in EXPECTED]
        ir, manifest, report = build_job(paths)
        result = inspect_conditional_job(json.loads(manifest), ir, report, paths)
        self.assertFalse(result['live_execution_eligible'])
        self.assertIn('TRANSITION_GEOMETRY_UNRESOLVED', {b['code'] for b in result['execution_blockers']})

    def test_fake_host_cannot_send_after_cancel(self):
        host = FakeHost(1)
        permit = host.claim()
        host.enqueue('command', 'G1 X1', permit)
        host.close()
        with self.assertRaises(SimulationError): host.transmit_one()
        with self.assertRaises(SimulationError): host.enqueue('command', 'G1 X2')

    def test_conditional_ir_remains_blocked(self):
        from test_conditional import SAMPLE
        paths = [Path(self.tmp.name) / ('s%d.gcode' % i) for i in (1, 2)]
        for path in paths: path.write_text(SAMPLE)
        ir, manifest, report = build_job(paths)
        result = inspect_conditional_job(json.loads(manifest), ir, report, paths)
        self.assertFalse(result['live_execution_eligible'])
        self.assertGreater(len(result['execution_blockers']), 0)


if __name__ == '__main__':
    unittest.main()
