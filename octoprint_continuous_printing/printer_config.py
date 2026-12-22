"""Resolve provisional review bounds without claiming physical travel limits."""
import math

from .core.conditional import analyze_segment
from .core.parser import ValidationError


def resolve(volume, overrides, paths=()):
    if volume.get('formFactor', 'rectangular') != 'rectangular' or volume.get('origin', 'lowerleft') != 'lowerleft':
        raise ValidationError('a rectangular printer profile with a front-left origin is required')
    dimensions = [volume.get(k) for k in ('width', 'depth', 'height')]
    if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in dimensions):
        raise ValidationError('configure width, depth and height in the active printer profile')
    keys = ('xmin', 'xmax', 'ymin', 'ymax', 'zmin', 'zmax')
    nominal = [[0.0, float(v)] for v in dimensions]
    limits = [p[:] for p in nominal]
    configured = []
    for i, key in enumerate(keys):
        value = overrides.get(key)
        if value not in (None, ''):
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValidationError('invalid configured travel limit: ' + key)
            limits[i // 2][i % 2] = value
            configured.append(key)
    if any(a >= b for a, b in limits):
        raise ValidationError('each configured travel minimum must be below its maximum')
    nominal_limits = [p[:] for p in limits]
    extensions = []
    # Only widen provisional XY simulation bounds for explicit absolute startup
    # service moves. This is not evidence of physical or firmware travel limits.
    for path in paths:
        segment = analyze_segment('source', path)
        absolute = True
        for record in segment['records']:
            if record['phase'] != 'initialization':
                continue
            cmd, params = record['command'], record['params']
            if cmd in ('G90', 'G91'):
                absolute = cmd == 'G90'
            elif absolute and cmd in ('G0', 'G1'):
                for axis, key in enumerate('XY'):
                    if key not in params:
                        continue
                    value = params[key]
                    for side in (0, 1):
                        limit_key = keys[axis * 2 + side]
                        outside = value < limits[axis][side] if side == 0 else value > limits[axis][side]
                        if outside and limit_key not in configured:
                            limits[axis][side] = value
                            extensions.append({'axis': key, 'value': value, 'source_line': record['line']})
    parking = []
    for key, default in (('parking_x', 0.0), ('parking_y', float(dimensions[1]))):
        value = overrides.get(key)
        if value in (None, ''):
            value = default
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValidationError('invalid parking coordinate: ' + key)
        parking.append(value)
    return {'limits': limits, 'nominal_limits': nominal, 'configured_or_nominal_limits': nominal_limits,
            'configured_limit_keys': configured, 'startup_service_extensions': extensions,
            'parking_xy': parking, 'home_xyz': [0.0, 0.0, 0.0],
            'bounds_status': 'VERIFIED_OVERRIDE' if len(configured) == 6 and overrides.get('limits_verified') else 'PROVISIONAL_REVIEW_ONLY'}
