"""Bounded simulation of an explicitly selected Marlin-like Cartesian dialect."""
from dataclasses import dataclass, replace
import math
from typing import Optional, Tuple
from .parser import ValidationError, Line
from .arcs import validate_arc


@dataclass
class State:
    xyz: Tuple[Optional[float], Optional[float], Optional[float]] = (None, None, None)
    xyz_absolute: Optional[bool] = None
    relative_e: Optional[bool] = None
    e_position: Optional[float] = None
    feed: Optional[float] = None
    e_delta: float = 0.0
    retract: float = 0.0
    hotend: Optional[float] = None
    bed: Optional[float] = None
    fan: Optional[float] = None
    acceleration: Tuple[Optional[float], Optional[float], Optional[float]] = (None, None, None)
    homed: bool = False
    plane: Optional[str] = None
    motion_limits: tuple = ()
    speed_percent: Optional[float] = None
    flow_percent: Optional[float] = None
    leveling: Optional[tuple] = None
    power_loss: Optional[bool] = None
    linear_advance_k: Optional[float] = None

    def copy(self):
        return replace(self)


ALLOWED = {'M900': 'K', 'G21': '', 'M117': '', 'M201': 'XYZE', 'M203': 'XYZE', 'M205': 'XYZE',
           'M220': 'S', 'M221': 'S', 'M73': 'PLR', 'M413': 'S', 'M420': 'SZ', 'M84': 'XYZE', 'G2': 'XYZEFIJP', 'G3': 'XYZEFIJP', 'G17': '', 'G0': 'XYZEF', 'G1': 'XYZEF', 'G28': '', 'G90': '', 'G91': '',
           'G92': 'E', 'M82': '', 'M83': '', 'M204': 'PRT',
           'M104': 'S', 'M109': 'S', 'M140': 'S', 'M190': 'S',
           'M106': 'S', 'M107': '', 'M400': ''}


def apply(state, line, profile, region):
    c, p = line.command, line.params
    if c is None:
        return
    if c not in ALLOWED or set(p) - set(ALLOWED[c]):
        raise ValidationError('line %d: unsupported command or parameters: %s' % (line.number, c))
    if c == 'M900':
        if set(p) != {'K'} or p['K'] is None or not 0 <= p['K'] <= 10:
            raise ValidationError('line %d: M900 requires K between 0 and 10' % line.number)
        state.linear_advance_k = p['K']
    elif c == 'G21':
        pass  # This dialect supports millimeters only; G20 is rejected.
    elif c in ('M201', 'M203', 'M205'):
        if not p or any(value is None or value <= 0 for value in p.values()):
            raise ValidationError('line %d: %s requires positive numeric values' % (line.number, c))
        settings = dict(state.motion_limits)
        settings.update({c + axis: value for axis, value in p.items()})
        state.motion_limits = tuple(sorted(settings.items()))
    elif c in ('M220', 'M221'):
        if set(p) != {'S'} or p['S'] <= 0:
            raise ValidationError('line %d: %s requires positive S' % (line.number, c))
        if c == 'M220':
            state.speed_percent = p['S']
        else:
            state.flow_percent = p['S']
    elif c in ('M73', 'M413', 'M420', 'M84'):
        if c not in profile.verified_commands:
            raise ValidationError('line %d: %s firmware capability unverified' % (line.number, c))
        if c == 'M73':
            if 'L' in p and 'M73_L' not in profile.verified_commands:
                raise ValidationError('line %d: M73 L firmware capability unverified' % line.number)
            if not p or any(v is None or v < 0 for v in p.values()) or p.get('P', 0) > 100:
                raise ValidationError('line %d: invalid M73 parameters' % line.number)
        elif c == 'M413':
            if set(p) != {'S'} or p['S'] not in (0, 1):
                raise ValidationError('line %d: invalid M413' % line.number)
            state.power_loss = bool(p['S'])
        elif c == 'M420':
            if set(p) != {'S', 'Z'} or p['S'] not in (0, 1) or p['Z'] < 0:
                raise ValidationError('line %d: invalid M420' % line.number)
            if p['S'] and not profile.mesh_verified:
                raise ValidationError('line %d: mesh availability is unverified' % line.number)
            state.leveling = (p['S'], p['Z'])
        elif c == 'M84':
            if region != 'shutdown' or any(v is not None for v in p.values()):
                raise ValidationError('line %d: M84 is only supported as shutdown axis flags' % line.number)
            state.homed = False
    elif c == 'G17':
        if profile.workspace_planes is not True:
            raise ValidationError('line %d: G17 requires confirmed workspace-plane capability' % line.number)
        state.plane = 'XY'
    elif c in ('G2', 'G3'):
        if profile.workspace_planes is None or (profile.workspace_planes and state.plane != 'XY'):
            raise ValidationError('line %d: arc plane is unknown' % line.number)
        validate_arc(state, line, profile)
        linear = Line(line.number, line.raw, 'G1', {k: v for k, v in p.items() if k in 'XYZEF'}, line.comment)
        apply(state, linear, profile, region)
    elif c == 'G28':
        if region != 'startup' or state.homed:
            raise ValidationError('line %d: homing is allowed once in startup only' % line.number)
        state.xyz = tuple(profile.home_xyz if profile.home_xyz is not None else profile.min_xyz)
        state.homed = True
    elif c in ('G90', 'G91'):
        state.xyz_absolute = c == 'G90'
        # Marlin G90/G91 clear M82/M83 overrides; E follows XYZ mode.
        state.relative_e = c == 'G91'
    elif c in ('M82', 'M83'):
        state.relative_e = c == 'M83'
    elif c == 'G92':
        if set(p) != {'E'}:
            raise ValidationError('line %d: only explicit G92 E is supported' % line.number)
        state.e_position = p['E']
    elif c in ('G0', 'G1'):
        if not state.homed or state.xyz_absolute is None or state.relative_e is None:
            raise ValidationError('line %d: motion requires homed XYZ and known modes' % line.number)
        xyz = list(state.xyz)
        for i, axis in enumerate('XYZ'):
            if axis in p:
                xyz[i] = p[axis] if state.xyz_absolute else xyz[i] + p[axis]
                if not math.isfinite(xyz[i]) or not profile.min_xyz[i] <= xyz[i] <= profile.max_xyz[i]:
                    raise ValidationError('line %d: %s outside machine envelope' % (line.number, axis))
        if 'F' in p and p['F'] <= 0:
            raise ValidationError('line %d: feedrate must be positive' % line.number)
        if 'F' not in p and state.feed is None:
            raise ValidationError('line %d: unknown feedrate' % line.number)
        delta = 0.0
        e_position = state.e_position
        if 'E' in p:
            if state.relative_e:
                delta = p['E']
                e_position = None if e_position is None else e_position + delta
            else:
                if e_position is None:
                    raise ValidationError('line %d: absolute extrusion position unknown; use G92 E' % line.number)
                delta = p['E'] - e_position
                e_position = p['E']
        if (not math.isfinite(delta) or not math.isfinite(state.e_delta + delta) or
                not math.isfinite(state.retract - delta) or
                (e_position is not None and not math.isfinite(e_position))):
            raise ValidationError('line %d: extrusion calculation is nonfinite' % line.number)
        state.xyz = tuple(xyz)
        state.feed = p.get('F', state.feed)
        state.e_position = e_position
        state.e_delta += delta
        state.retract = max(0.0, state.retract - delta)
    elif c == 'M204':
        if not p or any(v <= 0 for v in p.values()):
            raise ValidationError('line %d: M204 requires positive P, R or T' % line.number)
        state.acceleration = tuple(p.get(k, state.acceleration[i]) for i, k in enumerate('PRT'))
    elif c in ('M104', 'M109', 'M140', 'M190'):
        if set(p) != {'S'}:
            raise ValidationError('line %d: temperature requires S' % line.number)
        limit = profile.max_hotend if c in ('M104', 'M109') else profile.max_bed
        if not 0 <= p['S'] <= limit:
            raise ValidationError('line %d: temperature outside profile' % line.number)
        if region == 'body' and p['S'] == 0:
            raise ValidationError('line %d: heater shutdown in body' % line.number)
        if c in ('M104', 'M109'):
            state.hotend = p['S']
        else:
            state.bed = p['S']
    elif c == 'M106':
        if set(p) != {'S'} or not 0 <= p['S'] <= 255:
            raise ValidationError('line %d: fan requires S between 0 and 255' % line.number)
        state.fan = p['S']
    elif c == 'M107':
        state.fan = 0.0
