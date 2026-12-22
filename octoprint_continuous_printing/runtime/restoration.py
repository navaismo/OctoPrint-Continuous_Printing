"""Plan and verify restricted, non-motion checkpoint restoration commands."""
from dataclasses import asdict, dataclass, fields
import math
from ..core.modal_state import State, apply
from ..core.models import MachineProfile
from ..core.parser import ValidationError, parse


@dataclass(frozen=True)
class RestorationPlan:
    checkpoint: str
    execution_mode: str
    commands: tuple
    transitions: tuple
    barriers: tuple
    preconditions: tuple
    diagnostics: tuple
    blockers: tuple

    @property
    def ready(self):
        return not self.blockers


class StateRestorationPlanner:
    """Build restricted restoration plans without owning a printer connection."""
    def plan(self, current, required, profile, checkpoint, execution_mode, constraints):
        return plan_restoration(current, required, profile, checkpoint, execution_mode, constraints)


def plan_restoration(current, required, profile, checkpoint, execution_mode, constraints):
    """Return a fail-closed plan; all command semantics use the backbone state tracker."""
    blockers, diagnostics, commands, transitions = [], [], [], []
    preconditions = ('checkpoint_confirmed', 'prior_barrier_completed', 'position_confident',
                     'thermal_fault_absent', 'temperature_ready_before_resume')
    barriers = ('prior_motion_drain', 'restoration_completion')
    if not isinstance(current, State) or not isinstance(required, State) or not isinstance(profile, MachineProfile):
        raise TypeError('current, required, and profile must be typed state/profile objects')
    if not isinstance(checkpoint, str) or not checkpoint or execution_mode not in ('SIMULATION', 'LIVE'):
        raise ValueError('checkpoint and execution mode must be explicit')
    if not isinstance(constraints, dict):
        raise TypeError('safety constraints must be explicit')
    if execution_mode == 'LIVE':
        blockers.append('LIVE_EXECUTION_DISABLED')
    if profile.firmware_id != 'marlin':
        blockers.append('FIRMWARE_SEMANTICS_UNVERIFIED')
    for key in ('checkpoint_confirmed', 'prior_barrier_completed', 'position_confident', 'thermal_fault_absent'):
        if constraints.get(key) is not True:
            blockers.append('PRECONDITION_' + key.upper())
    if not current.homed or current.xyz_absolute is None or current.relative_e is None or any(v is None for v in current.xyz):
        blockers.append('CURRENT_MOTION_STATE_UNKNOWN')
    if required.xyz_absolute is None or required.relative_e is None or not required.homed or any(v is None for v in required.xyz):
        blockers.append('REQUIRED_MOTION_STATE_UNKNOWN')
    for state in (current, required):
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in state.xyz):
            blockers.append('INVALID_POSITION')
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in (state.e_delta, state.retract)):
            blockers.append('INVALID_EXTRUSION_STATE')
    for name in ('xyz', 'homed', 'e_delta', 'retract', 'leveling'):
        if getattr(current, name) != getattr(required, name):
            blockers.append('PHYSICAL_OR_UNSUPPORTED_STATE_' + name.upper())
    if blockers:
        return RestorationPlan(checkpoint, execution_mode, (), (), barriers, preconditions, (), tuple(blockers))
    state = current.copy()

    def emit(command):
        before = asdict(state)
        try:
            apply(state, parse(command)[0], profile, 'body')
        except (ValidationError, ValueError, TypeError) as exc:
            blockers.append('UNSUPPORTED_RESTORATION_COMMAND')
            diagnostics.append(str(exc))
            return False
        commands.append(command)
        transitions.append({'command': command, 'before': before, 'after': asdict(state)})
        return True

    def number(value):
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError('restoration value must be finite')
        return format(value, '.15g')

    try:
        # Marlin G90/G91 clear E overrides, so restore XYZ mode before E mode.
        if state.xyz_absolute != required.xyz_absolute:
            emit('G90' if required.xyz_absolute else 'G91')
        if state.relative_e != required.relative_e:
            emit('M83' if required.relative_e else 'M82')
        if state.e_position != required.e_position:
            if required.e_position is None or state.e_position is None:
                blockers.append('EXTRUSION_COORDINATE_UNKNOWN')
            else:
                emit('G92 E' + number(required.e_position))
        if state.feed != required.feed:
            if required.feed is None:
                blockers.append('FEEDRATE_UNKNOWN')
            else:
                emit('G1 F' + number(required.feed))
        for name, code in (('hotend', 'M104 S'), ('bed', 'M140 S'), ('fan', 'M106 S')):
            before, target = getattr(state, name), getattr(required, name)
            if before != target:
                if target is None:
                    blockers.append(name.upper() + '_TARGET_UNKNOWN')
                else:
                    emit(code + number(target))
        accel = [(axis, value) for axis, value, old in zip('PRT', required.acceleration, state.acceleration) if value != old]
        if any(value is None for _, value in accel):
            blockers.append('ACCELERATION_UNKNOWN')
        elif accel:
            emit('M204 ' + ' '.join(axis + number(value) for axis, value in accel))
        old_limits, new_limits = dict(state.motion_limits), dict(required.motion_limits)
        if set(old_limits) - set(new_limits):
            blockers.append('MOTION_LIMITS_UNKNOWN')
        else:
            for code in ('M201', 'M203', 'M205'):
                updates = [(axis, new_limits[code + axis]) for axis in 'XYZE'
                           if code + axis in new_limits and old_limits.get(code + axis) != new_limits[code + axis]]
                if updates:
                    emit(code + ' ' + ' '.join(axis + number(value) for axis, value in updates))
        if state.linear_advance_k != required.linear_advance_k:
            if required.linear_advance_k is None:
                blockers.append('LINEAR_ADVANCE_K_UNKNOWN')
            else:
                emit('M900 K' + number(required.linear_advance_k))
        for name, code in (('speed_percent', 'M220 S'), ('flow_percent', 'M221 S')):
            before, target = getattr(state, name), getattr(required, name)
            if before != target:
                if target is None:
                    blockers.append(name.upper() + '_UNKNOWN')
                else:
                    emit(code + number(target))
    except (TypeError, ValueError, OverflowError) as exc:
        blockers.append('INVALID_RESTORATION_VALUE')
        diagnostics.append(str(exc))
    for field in fields(state):
        if getattr(state, field.name) != getattr(required, field.name):
            blockers.append('STATE_MISMATCH_' + field.name.upper())
    if blockers:
        # Partial commands are never authorized for submission.
        commands, transitions = [], []
    return RestorationPlan(checkpoint, execution_mode, tuple(commands), tuple(transitions), barriers,
                           preconditions, tuple(diagnostics), tuple(dict.fromkeys(blockers)))
