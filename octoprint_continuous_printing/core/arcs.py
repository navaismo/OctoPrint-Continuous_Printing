"""Exact XY-plane arc extrema, independent of firmware interpolation."""
import math
from .parser import ValidationError

TAU = 2 * math.pi


def validate_arc(state, line, profile):
    p = line.params
    if not {'I', 'J'} & set(p):
        raise ValidationError('line %d: arc requires I or J center offset' % line.number)
    if 'P' in p:
        if profile.arc_p_circles is not True:
            raise ValidationError('line %d: P arc semantics require explicitly enabled ARC_P_CIRCLES' % line.number)
        if not p['P'].is_integer() or not 0 <= p['P'] <= 100:
            raise ValidationError('line %d: invalid P circle count' % line.number)
    if not state.homed or state.xyz_absolute is None or state.relative_e is None:
        raise ValidationError('line %d: arc requires known homed state and modes' % line.number)
    x, y, z = state.xyz
    cx, cy = x + p.get('I', 0), y + p.get('J', 0)
    radius = math.hypot(x - cx, y - cy)
    if not math.isfinite(radius) or radius <= 1e-9:
        raise ValidationError('line %d: arc radius is zero or nonfinite' % line.number)
    end_x = p.get('X', x) if state.xyz_absolute else x + p.get('X', 0)
    end_y = p.get('Y', y) if state.xyz_absolute else y + p.get('Y', 0)
    end_radius = math.hypot(end_x - cx, end_y - cy)
    if not math.isfinite(end_radius) or abs(end_radius - radius) > max(0.01, radius * 0.001):
        raise ValidationError('line %d: inconsistent arc endpoint radius' % line.number)
    a = math.atan2(y - cy, x - cx)
    b = math.atan2(end_y - cy, end_x - cx)
    full = math.hypot(end_x - x, end_y - y) < 1e-9
    clockwise = line.command == 'G2'
    sweep = (a - b) % TAU if clockwise else (b - a) % TAU
    if full or p.get('P', 0) > 0:
        sweep = TAU
    elif sweep < 1e-12:
        raise ValidationError('line %d: ambiguous arc sweep' % line.number)
    candidates = [(x, y), (end_x, end_y)]
    for angle in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
        distance = (a - angle) % TAU if clockwise else (angle - a) % TAU
        if distance <= sweep + 1e-12:
            candidates.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    for px, py in candidates:
        if (not profile.min_xyz[0] - 1e-9 <= px <= profile.max_xyz[0] + 1e-9 or
                not profile.min_xyz[1] - 1e-9 <= py <= profile.max_xyz[1] + 1e-9):
            raise ValidationError('line %d: arc trajectory outside machine envelope' % line.number)
