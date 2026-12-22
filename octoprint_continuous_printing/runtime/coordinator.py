"""Simulation-only job coordination with a closed-by-default checkpoint gate."""
import copy
import math
import threading
from dataclasses import asdict
from .contracts import ManualTransport, RuntimeErrorState, ThermalPolicy, TransportRequest, validate_simulated_fixture
from .simulation import FakeHost, SimulationError
from .restoration import StateRestorationPlanner
from ..core.models import MachineProfile


class SimulationCoordinator:
    """Coordinate one validated synthetic job; this class has no printer interface."""
    def __init__(self, job_id, artifact, manifest, source_paths, host, journal, thermal_policy, _registry_token=None):
        if _registry_token is not RuntimeRegistry._token:
            raise RuntimeErrorState('create jobs through the runtime registry')
        if not isinstance(job_id, str) or not job_id or type(host) is not FakeHost:
            raise RuntimeErrorState('a job identity and isolated fake host are required')
        if not isinstance(thermal_policy, ThermalPolicy):
            raise RuntimeErrorState('explicit simulation thermal policy required')
        if journal.path.exists():
            raise RuntimeErrorState('existing journal requires recovery; automatic restart is disabled')
        validate_simulated_fixture(manifest, artifact, source_paths)
        self.job_id, self.host, self.journal, self.policy = job_id, host, journal, thermal_policy
        self._permit = host.claim()
        host.configure(MachineProfile(**manifest['profile']), self._permit)
        self._manifest, self._artifact, self._source_paths = copy.deepcopy(manifest), artifact, dict(source_paths)
        self._lock = threading.RLock()
        self.total = len(manifest['segments'])
        self._chunks = self._make_chunks()
        self.lifecycle, self.phase, self.segment = 'IDLE', None, 0
        self.checkpoint, self.expected_action = None, 'start'
        self.events, self.pending = [], []
        self._barrier = None
        self._resume_kind = None
        self._saved_state = None
        self._paused_pending = None
        self._pause_count = 0
        self.transport = None
        self.wait_started = None
        self.last_time = 0
        self.position_confident = True
        self.thermal_fault = False
        self.reconciliation_steps = []
        self.restoration_commands = []
        self.thermal_state = {'hotend_target_c': thermal_policy.printing_c,
                              'bed_target_c': thermal_policy.bed_c,
                              'bed_retained': thermal_policy.retain_bed,
                              'temperature_ready': False}
        self.mode = 'SIMULATION'
        self.live_execution_eligible = False
        self.execution_blockers = ('SIMULATION_ONLY', 'PHYSICAL_TRANSITION_UNVERIFIED', 'NO_LIVE_HOST_ADAPTER')
        self._emit('runtime_created')

    def _make_chunks(self):
        lines = self._artifact.decode('utf-8').splitlines()
        markers = ['; OCP SEGMENT %d' % i for i in range(1, self.total + 1)]
        if any(lines.count(marker) != 1 for marker in markers):
            raise RuntimeErrorState('invalid segment markers')
        positions = [lines.index(marker) for marker in markers]
        if positions != sorted(positions):
            raise RuntimeErrorState('segment markers out of order')
        checkpoints = {c['id']: c['after_output_line'] - 1 for c in self._manifest['checkpoints']}
        last_body = [m['output_line'] - 1 for m in self._manifest['source_map']
                     if m['segment'] == self.total and m['source_line'] <= self._manifest['segments'][-1]['body_end']]
        if not last_body:
            raise RuntimeErrorState('missing final body provenance')
        final_start = max(last_body) + 1
        def commands(start, end):
            selected = [line.strip() for line in lines[start:end] if line.strip() and not line.lstrip().startswith(';')]
            if any(line.startswith('@') for line in selected):
                raise RuntimeErrorState('host directives are forbidden')
            return selected
        startup = commands(0, positions[0])
        pairs = []
        for i in range(1, self.total + 1):
            insert = checkpoints['insert_%d' % i]
            end = checkpoints['reposition_%d' % i] if i < self.total else final_start
            if not positions[i - 1] < insert < end:
                raise RuntimeErrorState('invalid checkpoint ordering')
            pairs.append((commands(positions[i - 1] + 1, insert), commands(insert + 1, end)))
        return startup, pairs, commands(final_start, len(lines))

    def status(self):
        return {'job_id': self.job_id, 'lifecycle': self.lifecycle, 'phase': self.phase,
                'segment': self.segment, 'total_segments': self.total, 'checkpoint': self.checkpoint,
                'segment_id': 's%d' % self.segment if self.segment else None,
                'checkpoint_type': self._resume_kind if self.checkpoint else None,
                'expected_action': self.expected_action, 'execution_mode': self.mode,
                'live_execution_eligible': False, 'execution_blockers': list(self.execution_blockers),
                'position_confident': self.position_confident, 'thermal_fault': self.thermal_fault,
                'thermal': dict(self.thermal_state),
                'reconciliation_steps': list(self.reconciliation_steps),
                'restoration_commands': list(self.restoration_commands),
                'transport': ({'request': asdict(self.transport.request), 'status': self.transport.status}
                              if self.transport is not None else None)}

    def _emit(self, kind):
        event = {'schema_version': 1, 'sequence': len(self.events) + 1, 'type': kind,
                 **self.status(), 'progress': {'completed_segments': max(0, min(self.segment - (self.lifecycle != 'COMPLETE'), self.total))},
                 'thumbnail_ref': None}
        self.events.append(event)
        try:
            self.journal.write(self.status(), self.events)
        except Exception:
            self.lifecycle, self.expected_action = 'FAULT', 'inspect_journal'
            self.host.close()
            raise

    def _phase(self, phase):
        self.phase = phase
        self._emit('manufacturing_phase_changed')

    def _require(self, *states):
        if self.lifecycle not in states or not self.host.connected or self.host.closed:
            raise RuntimeErrorState('operation is invalid in the current runtime state')

    def start(self, mode='SIMULATION'):
        with self._lock:
            self._require('IDLE')
            if mode != 'SIMULATION':
                raise RuntimeErrorState('live execution is disabled')
            validate_simulated_fixture(self._manifest, self._artifact, self._source_paths)
            self.lifecycle, self.segment, self.expected_action = 'PREPARING', 1, 'pump'
            self._emit('job_started')
            self._phase('INITIALIZATION')
            self.pending = list(self._chunks[0])
            self._stage = 'initialization'

    def _segment_start(self):
        self.lifecycle = 'PRINTING'
        self._emit('segment_started')
        self._phase('ALIGNMENT')
        self._phase('BASE_PRINTING')
        self.pending = list(self._chunks[1][self.segment - 1][0])
        self._stage = 'base'

    def pump(self):
        """Fill the fake host queue only up to the next checkpoint."""
        with self._lock:
            self._require('PREPARING', 'PRINTING', 'DRAINING', 'FINALIZING')
            while self.pending:
                region = 'startup' if self._stage == 'initialization' else ('shutdown' if self._stage == 'finalization' else 'body')
                if self.host.enqueue('command', self.pending[0], self._permit, region) is None:
                    return
                self.pending.pop(0)
            if self.lifecycle == 'DRAINING':
                if self._barrier is None:
                    self._barrier = self.host.enqueue('barrier', self.checkpoint, self._permit)
                return
            if self._stage == 'initialization':
                self._segment_start()
                return self.pump()
            if self._stage == 'overprint' and self.segment == self.total:
                self.lifecycle, self._stage = 'FINALIZING', 'finalization'
                self._phase('FINALIZATION')
                self.pending = list(self._chunks[2])
                return self.pump()
            if self._stage in ('base', 'overprint', 'finalization'):
                kind = 'insertion' if self._stage == 'base' else ('reposition' if self._stage == 'overprint' and self.segment < self.total else 'completion')
                if kind == 'reposition':
                    self._phase('FABRIC_REPOSITIONING')
                self.checkpoint = ('insert_%d' if kind == 'insertion' else 'reposition_%d' if kind == 'reposition' else 'complete_%d') % self.segment
                self._resume_kind = kind
                self.lifecycle, self.expected_action = 'DRAINING', 'wait_for_barrier'
                self.host.seal(self._permit)
                self._emit('checkpoint_reached' if kind != 'completion' else 'finalization_draining')
                self._barrier = self.host.enqueue('barrier', self.checkpoint, self._permit)

    def barrier_acknowledged(self, sequence, now):
        with self._lock:
            self._require('DRAINING')
            if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
                raise RuntimeErrorState('a finite monotonic time is required')
            if now < self.last_time:
                raise RuntimeErrorState('time cannot move backwards')
            self.last_time = now
            if sequence != self._barrier or not self.host.barrier_complete(sequence):
                raise RuntimeErrorState('barrier acknowledgement is not correlated or complete')
            self._barrier = None
            if self._resume_kind == 'completion':
                self.checkpoint = None
                self.lifecycle, self.expected_action = 'COMPLETE', 'none'
                self._emit('segment_completed')
                self._emit('job_completed')
                return
            self.lifecycle, self.expected_action, self.wait_started = 'WAITING', 'confirm_checkpoint', now
            self._saved_state = self.host.state.copy()
            self.reconciliation_steps = []
            self.restoration_commands = []
            self.thermal_state['hotend_target_c'] = self.policy.standby_c
            self.thermal_state['temperature_ready'] = False
            if self.policy.standby_c is not None:
                self.host.state.hotend = self.policy.standby_c
            if self.policy.retain_bed is not True:
                self.thermal_state['bed_target_c'] = None
                self.host.state.bed = None
            if self._resume_kind == 'insertion':
                self._phase('MATERIAL_INSERTION')
            elif self._resume_kind == 'reposition':
                displacement = self._manifest['segments'][self.segment - 1].get('advance_after_mm')
                self.transport = ManualTransport(TransportRequest(self.checkpoint, 'manual fabric reposition',
                                                 displacement, 'operator alignment required',
                                                 'operator clearance confirmation required'))
            self._emit('checkpoint_ready')

    def confirm(self, job_id, checkpoint, authorized, aligned, clearance, now):
        with self._lock:
            self._require('WAITING')
            self.tick(now)
            self._require('WAITING')
            if job_id != self.job_id or checkpoint != self.checkpoint:
                raise RuntimeErrorState('stale job or checkpoint')
            if authorized is not True or aligned is not True or clearance is not True:
                raise RuntimeErrorState('authorization, alignment and clearance confirmation required')
            if self.transport:
                self.transport.confirm(checkpoint, authorized, aligned, clearance)
            self.lifecycle, self.expected_action = 'CONFIRMING', 'restore_state'
            self._emit('confirmation_received')

    def pause(self):
        """Gate new simulated commands and drain the already submitted queue."""
        with self._lock:
            self._require('PRINTING')
            self._pause_count += 1
            self._paused_pending, self.pending = self.pending, []
            self._resume_kind = 'manual_pause'
            self.checkpoint = 'pause_%d' % self._pause_count
            self.lifecycle, self.expected_action = 'DRAINING', 'wait_for_barrier'
            self.host.seal(self._permit)
            self._emit('manual_pause_requested')
            self._barrier = self.host.enqueue('barrier', self.checkpoint, self._permit)

    def begin_restoration(self, now):
        with self._lock:
            self._require('CONFIRMING')
            self.tick(now)
            self._require('CONFIRMING')
            self.lifecycle, self.expected_action = 'RESTORING', 'complete_restoration'
            self._emit('restoration_started')

    def prepare_restoration(self, restored, temperature_ready, position_confident, now):
        """Authorize a plan while keeping all printing commands behind the gate."""
        with self._lock:
            self._require('RESTORING')
            self.tick(now)
            self._require('RESTORING')
            if getattr(self, '_restoration_plan', None) is not None:
                raise RuntimeErrorState('restoration is already planned')
            if (restored is not True or type(temperature_ready) is not bool or position_confident is not True or
                    self.thermal_fault or not self.position_confident):
                self.fault('restoration_failed')
                raise RuntimeErrorState('restoration or safety state unresolved')
            try:
                validate_simulated_fixture(self._manifest, self._artifact, self._source_paths)
            except Exception:
                self.fault('source_integrity_failure')
                raise
            plan = StateRestorationPlanner().plan(self.host.state, self._saved_state, self.host.profile, self.checkpoint,
                        self.mode, {'checkpoint_confirmed': True, 'prior_barrier_completed': True,
                                    'position_confident': self.position_confident,
                                    'thermal_fault_absent': not self.thermal_fault})
            if not plan.ready:
                self.fault('restoration_plan_blocked')
                raise RuntimeErrorState('state reconciliation failed: ' + ', '.join(plan.blockers))
            self.host.authorize_restoration(plan.commands, self._permit)
            self._restoration_plan = plan
            self._restoration_remaining = list(plan.commands)
            self._restoration_inflight = None
            self._restoration_is_barrier = False
            self.expected_action = 'pump_restoration'
            self._emit('restoration_planned')

    def pump_restoration(self, now):
        """Queue at most one authorized operation; completion is acknowledged separately."""
        with self._lock:
            self._require('RESTORING')
            self.tick(now)
            self._require('RESTORING')
            if getattr(self, '_restoration_plan', None) is None:
                raise RuntimeErrorState('restoration must be planned first')
            if self._restoration_inflight is not None:
                return None
            is_barrier = not self._restoration_remaining
            payload = 'restore:' + self.checkpoint if is_barrier else self._restoration_remaining[0]
            sequence = self.host.enqueue('barrier' if is_barrier else 'restoration', payload, self._permit)
            if sequence is None:
                return None
            if not is_barrier:
                self._restoration_remaining.pop(0)
            self._restoration_inflight, self._restoration_is_barrier = sequence, is_barrier
            self.expected_action = 'wait_for_restoration_ack'
            return sequence

    def acknowledge_restoration(self, sequence, now, temperature_ready):
        with self._lock:
            self._require('RESTORING')
            self.tick(now)
            self._require('RESTORING')
            if sequence != getattr(self, '_restoration_inflight', None) or sequence is None:
                raise RuntimeErrorState('unexpected restoration acknowledgement')
            packet = next((p for p in self.host.completed if p.sequence == sequence), None)
            if packet is None or (self._restoration_is_barrier and not self.host.barrier_complete(sequence)):
                raise RuntimeErrorState('restoration operation is not complete')
            if not self._restoration_is_barrier:
                self.restoration_commands.append(packet.payload)
                self._restoration_inflight = None
                self.expected_action = 'pump_restoration'
                return
            if temperature_ready is not True or not self.position_confident or self.thermal_fault:
                self.fault('restoration_failed')
                raise RuntimeErrorState('restoration readiness lost')
            try:
                validate_simulated_fixture(self._manifest, self._artifact, self._source_paths)
            except Exception:
                self.fault('source_integrity_failure')
                raise
            if self.host.state != self._saved_state:
                self.fault('restoration_failed')
                raise RuntimeErrorState('state restoration did not match the snapshot')
            self.reconciliation_steps = sorted({key for item in self._restoration_plan.transitions for key in item['before']
                                                if item['before'][key] != item['after'][key]})
            self._restoration_plan, self._restoration_inflight = None, None
            self.thermal_state['hotend_target_c'] = self.policy.printing_c
            self.thermal_state['bed_target_c'] = self.policy.bed_c
            self.thermal_state['temperature_ready'] = True
            self._emit('restoration_completed')
            kind = self._resume_kind
            self.checkpoint, self.transport, self.wait_started = None, None, None
            self.lifecycle, self.expected_action = 'PRINTING', 'pump'
            self.host.open_gate(self._permit)
            self._emit('printing_resumed')
            if kind == 'manual_pause':
                self.pending, self._paused_pending = self._paused_pending, None
            elif kind == 'insertion':
                self._phase('OVERPRINTING')
                self.pending = list(self._chunks[1][self.segment - 1][1])
                self._stage = 'overprint'
            else:
                self._emit('segment_completed')
                self.segment += 1
                self._segment_start()

    def complete_restoration(self, restored, temperature_ready, position_confident, now):
        """Convenience driver for the deterministic fake host, never a real host."""
        if temperature_ready is not True:
            with self._lock:
                self._require('RESTORING')
                self.fault('restoration_failed')
                raise RuntimeErrorState('temperature readiness unresolved')
        self.prepare_restoration(restored, temperature_ready, position_confident, now)
        try:
            while self.lifecycle == 'RESTORING':
                sequence = self.pump_restoration(now)
                if sequence is None or self.host.transmit_one() is None:
                    raise SimulationError('restoration queue unavailable')
                completed = self.host.complete_one()
                if completed is None or completed.sequence != sequence:
                    raise SimulationError('restoration completion unconfirmed')
                self.acknowledge_restoration(sequence, now, temperature_ready)
        except Exception as exc:
            if self.lifecycle not in ('CANCELLED', 'FAULT', 'RECOVERY_REQUIRED'):
                self.fault('restoration_failed')
            raise RuntimeErrorState('state reconciliation failed') from exc

    def tick(self, now):
        with self._lock:
            if type(now) not in (int, float) or not math.isfinite(now) or now < self.last_time:
                raise RuntimeErrorState('a finite monotonic time is required')
            self.last_time = now
            if self.lifecycle in ('WAITING', 'CONFIRMING', 'RESTORING') and self.wait_started is not None:
                if self.policy.max_wait_seconds is not None and now - self.wait_started >= self.policy.max_wait_seconds:
                    self.fault('checkpoint_timeout')
                elif self.policy.stepper_timeout_seconds is not None and now - self.wait_started >= self.policy.stepper_timeout_seconds:
                    self.position_confident = False
                    self.fault('position_confidence_lost')

    def fault(self, reason):
        with self._lock:
            if self.lifecycle in ('COMPLETE', 'CANCELLED', 'FAULT', 'RECOVERY_REQUIRED'):
                raise RuntimeErrorState('job is already terminal')
            if self.transport:
                self.transport.fail()
            self.thermal_fault = reason == 'thermal_fault' or self.thermal_fault
            self.host.close()
            self.pending.clear()
            self.lifecycle, self.expected_action = 'FAULT', reason
            self._emit('job_fault')

    def handle_warning(self, command, category):
        """Handle explicitly classified fake-host warnings; unknown warnings fault."""
        with self._lock:
            self._require('PREPARING', 'PRINTING', 'DRAINING', 'WAITING', 'CONFIRMING', 'RESTORING', 'FINALIZING')
            if (command == 'G17' and category == 'unknown_command_fixed_xy' and
                    self._manifest['profile'].get('workspace_planes') is False):
                self._emit('compatibility_warning')
            else:
                self.fault('unexpected_host_warning')

    def disconnect(self):
        with self._lock:
            if self.lifecycle in ('COMPLETE', 'CANCELLED', 'FAULT', 'RECOVERY_REQUIRED'):
                raise RuntimeErrorState('job is already terminal')
            self.host.disconnect()
            self.pending.clear()
            self.position_confident = False
            self.lifecycle, self.expected_action = 'RECOVERY_REQUIRED', 'manual_recovery'
            self._emit('recovery_required')

    def cancel(self):
        with self._lock:
            if self.lifecycle in ('COMPLETE', 'CANCELLED', 'FAULT', 'RECOVERY_REQUIRED'):
                raise RuntimeErrorState('job is already terminal')
            if self.transport:
                self.transport.cancel()
            self.host.close()
            self.pending.clear()
            self.lifecycle, self.expected_action = 'CANCELLED', 'none'
            self._emit('job_cancelled')


class RuntimeRegistry:
    """Allow one explicitly created simulation; never activate from G-code."""
    _lock = threading.Lock()
    _active = None
    _token = object()

    @property
    def active(self):
        return type(self)._active

    def create(self, *args, **kwargs):
        with self._lock:
            if self.active is not None and self.active.lifecycle not in ('COMPLETE', 'CANCELLED', 'FAULT', 'RECOVERY_REQUIRED'):
                raise RuntimeErrorState('another simulation owns the active job')
            kwargs['_registry_token'] = self._token
            type(self)._active = SimulationCoordinator(*args, **kwargs)
            return type(self)._active
