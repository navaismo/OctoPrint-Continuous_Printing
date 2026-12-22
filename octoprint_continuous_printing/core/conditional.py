"""Conditional source analysis for non-executable OrcaSlicer job IR.

This analyzer records source-level states, not observed firmware or hardware states.
It intentionally supports only the narrow command shapes implemented below.
"""
from dataclasses import asdict, replace
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
import math
import re
from pathlib import Path
from .modal_state import ALLOWED
from .parser import ValidationError, Line, parse
from .slicers.orca import inspect
from .transitions import symbolic_transition

MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_SEGMENTS = 16
MAX_JOB_SOURCE_BYTES = 8 * 1024 * 1024


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8')


def field(value=None, source_line=None, status='UNKNOWN'):
    return {'value': value, 'status': status, 'source_line': source_line, 'physically_verified': False}


def initial_state():
    return {key: field() for key in ('xyz_mode', 'e_mode', 'e_coordinate', 'x', 'y', 'z',
            'feed_mm_min', 'hotend_target_c', 'bed_target_c', 'fan_pwm', 'acceleration',
            'motion_limits', 'speed_percent', 'flow_percent', 'mesh', 'units', 'plane', 'linear_advance_k')}


def established(state, key, value, line):
    state[key] = field(value, line.number, 'SOURCE_ESTABLISHED')


def require_shape(line, phase):
    c, p, n = line.command, line.params, line.number
    if c is None:
        return
    if c not in ALLOWED or set(p) - set(ALLOWED[c]):
        raise ValidationError('line %d: unsupported command or parameters: %s' % (n, c))
    if c in ('G0', 'G1', 'G2', 'G3'):
        if 'F' in p and p['F'] <= 0:
            raise ValidationError('line %d: feed must be positive' % n)
        if c in ('G2', 'G3'):
            if not ({'I', 'J'} & set(p)) or math.hypot(p.get('I', 0), p.get('J', 0)) <= 1e-9:
                raise ValidationError('line %d: invalid arc center' % n)
            if 'P' in p and (not p['P'].is_integer() or not 0 <= p['P'] <= 100):
                raise ValidationError('line %d: invalid arc circle count' % n)
            # Full-circle helixes are the real-file scope; arbitrary endpoint arcs
            # require further conditional geometry analysis before IR generation.
            if 'X' in p or 'Y' in p:
                raise ValidationError('line %d: conditional IR supports full-circle XY arcs only' % n)
    elif c == 'G92' and set(p) != {'E'}:
        raise ValidationError('line %d: only G92 E is understood' % n)
    elif c in ('M201', 'M203', 'M204', 'M205') and (not p or any(v is None or v <= 0 for v in p.values())):
        raise ValidationError('line %d: invalid motion setting' % n)
    elif c == 'M900' and (set(p) != {'K'} or p['K'] is None or not 0 <= p['K'] <= 10):
        raise ValidationError('line %d: M900 requires K between 0 and 10' % n)
    elif c in ('M220', 'M221') and (set(p) != {'S'} or p['S'] <= 0):
        raise ValidationError('line %d: invalid speed or flow override' % n)
    elif c in ('M104', 'M109', 'M140', 'M190') and (set(p) != {'S'} or p['S'] < 0):
        raise ValidationError('line %d: invalid temperature target' % n)
    elif c == 'M106' and (set(p) != {'S'} or not 0 <= p['S'] <= 255):
        raise ValidationError('line %d: invalid fan setting' % n)
    elif c == 'M73' and (not p or any(v is None or v < 0 for v in p.values()) or p.get('P', 0) > 100):
        raise ValidationError('line %d: invalid progress metadata' % n)
    elif c == 'M413' and (set(p) != {'S'} or p['S'] not in (0, 1)):
        raise ValidationError('line %d: invalid power-loss setting' % n)
    elif c == 'M420' and (set(p) != {'S', 'Z'} or p['S'] not in (0, 1) or p['Z'] < 0):
        raise ValidationError('line %d: invalid leveling setting' % n)
    elif c == 'M84' and (phase != 'finalization' or any(v is not None for v in p.values())):
        raise ValidationError('line %d: M84 outside finalization or unsupported form' % n)
    elif c == 'G28' and phase != 'initialization':
        raise ValidationError('line %d: homing outside initialization' % n)


def observe(state, line, assumptions):
    """Propagate values only when command semantics establish them."""
    c, p = line.command, line.params
    if c is None:
        return
    if c in ('G90', 'G91'):
        established(state, 'xyz_mode', 'absolute' if c == 'G90' else 'relative', line)
        established(state, 'e_mode', 'absolute' if c == 'G90' else 'relative', line)
        assumptions.add('MARLIN_G90_G91_CLEAR_E_OVERRIDE')
    elif c in ('M82', 'M83'):
        established(state, 'e_mode', 'absolute' if c == 'M82' else 'relative', line)
    elif c == 'G21':
        established(state, 'units', 'mm', line)
        assumptions.add('G21_ESTABLISHES_MILLIMETERS')
    elif c == 'G17':
        established(state, 'plane', 'XY', line)
    elif c == 'G92':
        if state['units']['value'] == 'mm':
            established(state, 'e_coordinate', p['E'], line)
        else:
            state['e_coordinate'] = field()
            assumptions.add('MILLIMETER_UNITS_BEFORE_G21')
    elif c in ('G0', 'G1', 'G2', 'G3'):
        units_known = state['units']['value'] == 'mm'
        if not units_known:
            assumptions.add('MILLIMETER_UNITS_BEFORE_G21')
        if 'F' in p:
            if units_known:
                established(state, 'feed_mm_min', p['F'], line)
            else:
                state['feed_mm_min'] = {**field(None, line.number, 'CONDITIONAL'), 'raw_source_value': p['F']}
        mode = state['xyz_mode']['value']
        for axis in 'XYZ':
            if axis not in p:
                continue
            old = state[axis.lower()]['value']
            if mode == 'absolute' and units_known:
                established(state, axis.lower(), p[axis], line)
            elif mode == 'relative' and old is not None and units_known:
                established(state, axis.lower(), old + p[axis], line)
            else:
                state[axis.lower()] = field()
                assumptions.add('KNOWN_POSITIONING_MODE_AND_COORDINATES_FOR_MOTION')
        if 'E' in p:
            emode = state['e_mode']['value']
            old = state['e_coordinate']['value']
            if emode == 'absolute' and units_known:
                established(state, 'e_coordinate', p['E'], line)
                if old is None:
                    assumptions.add('KNOWN_ABSOLUTE_E_AT_FIRST_EXTRUSION')
            elif emode == 'relative' and old is not None and units_known:
                established(state, 'e_coordinate', old + p['E'], line)
            else:
                state['e_coordinate'] = field()
                if emode is None:
                    assumptions.add('KNOWN_EXTRUSION_MODE_FOR_MOTION')
    elif c in ('M104', 'M109'):
        assumptions.add('CELSIUS_TEMPERATURE_UNITS')
        established(state, 'hotend_target_c', p['S'], line)
        state['hotend_target_c']['status'] = 'CONDITIONAL'
    elif c in ('M140', 'M190'):
        assumptions.add('CELSIUS_TEMPERATURE_UNITS')
        established(state, 'bed_target_c', p['S'], line)
        state['bed_target_c']['status'] = 'CONDITIONAL'
    elif c in ('M106', 'M107'):
        established(state, 'fan_pwm', p.get('S', 0), line)
    elif c in ('M201', 'M203', 'M205', 'M204'):
        category = 'acceleration' if c == 'M204' else 'motion_limits'
        settings = dict(state[category]['value'] or {})
        status = 'SOURCE_ESTABLISHED' if state['units']['value'] == 'mm' else 'CONDITIONAL'
        settings.update({(k if c == 'M204' else c + k): field(v, line.number, status)
                         for k, v in p.items()})
        aggregate = 'CONDITIONAL' if any(v['status'] == 'CONDITIONAL' for v in settings.values()) else 'SOURCE_ESTABLISHED'
        state[category] = field(settings, line.number, aggregate)
        if not state['units']['value']:
            assumptions.add('MILLIMETER_UNITS_BEFORE_G21')
    elif c == 'M900':
        established(state, 'linear_advance_k', p['K'], line)
        assumptions.add('FIRMWARE_M900_K_SUPPORT_UNVERIFIED')
    elif c == 'M220':
        established(state, 'speed_percent', p['S'], line)
    elif c == 'M221':
        established(state, 'flow_percent', p['S'], line)
    elif c == 'M420':
        # Requested mesh activation is not proof a valid mesh was loaded.
        state['mesh'] = field({'requested_enabled': bool(p['S']), 'fade_height': p['Z'],
                               'mesh_available': None}, line.number, 'CONDITIONAL')
        if p['S']:
            assumptions.add('VALID_MESH_AND_LEVELING_COMMAND_SUPPORTED')
    elif c == 'G28':
        # Exact homing coordinates depend on firmware and machine settings.
        for axis in ('x', 'y', 'z'):
            state[axis] = field()
        assumptions.add('HOMING_SUCCEEDED_AND_COORDINATES_KNOWN')


def slicer_metadata(records):
    names = {'z_hop_types', 'z_hop', 'retraction_length', 'enable_arc_fitting', 'gcode_flavor', 'travel_slope'}
    found = {}
    for rec in records:
        match = re.match(r'^;\s*([a-z_]+)\s*=\s*(.*?)\s*$', rec['raw'], re.I) if rec['raw'].startswith(';') else None
        if match and match.group(1) in names:
            found.setdefault(match.group(1), []).append({'line': rec['line'], 'value': match.group(2)})
    return found


def helix_contexts(records, geometry):
    """Recognize the observed slicer travel shape without assuming physical retraction."""
    metadata = slicer_metadata(records)
    def one(name):
        values = metadata.get(name, [])
        return values[0]['value'] if len(values) == 1 else None
    try:
        retract = float(one('retraction_length'))
        hop = float(one('z_hop'))
        if not math.isfinite(retract) or not math.isfinite(hop) or retract <= 0 or hop <= 0:
            raise ValueError('invalid settings')
    except (ValueError, TypeError):
        retract = hop = None
    arcs = {arc['line']: arc for arc in geometry['arc_xy_extrema']}
    # Display-only reports do not alter the retraction or motion sequence.
    exec_indices = [i for i, rec in enumerate(records) if rec['command'] and rec['command'] not in ('M73', 'M117')]
    ordinal = {idx: n for n, idx in enumerate(exec_indices)}
    state, assumptions, last_type = initial_state(), set(), None
    result = []
    def ref(rec):
        return {'line': rec['line'], 'command': rec['command'], 'raw': rec['raw']}
    for i, rec in enumerate(records):
        match = re.match(r'^;\s*TYPE:(.*)$', rec['raw'], re.I) if rec['raw'].startswith(';') else None
        if match:
            last_type = {'line': rec['line'], 'value': match.group(1).strip()}
        if rec['phase'] in ('initialization', 'body') and rec['command'] in ('G2', 'G3'):
            pos = ordinal[i]
            previous = [records[j] for j in exec_indices[max(0, pos - 2):pos]]
            following = [records[j] for j in exec_indices[pos + 1:pos + 6]]
            arc = arcs.get(rec['line']) or {}
            before_e = json.loads(json.dumps(state['e_coordinate']))
            e_mode = state['e_mode']['value']
            # Allow display progress reports between travel, descent and unretraction.
            motion_next = [x for x in following if x['command'] != 'M73']
            pre_retract = previous[-2] if len(previous) == 2 else None
            plane_command = previous[-1] if previous else None
            travel = motion_next[0] if len(motion_next) >= 1 else None
            descent = motion_next[1] if len(motion_next) >= 2 else None
            unretract = motion_next[2] if len(motion_next) >= 3 else None
            pp = pre_retract['params'] if pre_retract else {}
            tp = travel['params'] if travel else {}
            dp = descent['params'] if descent else {}
            up = unretract['params'] if unretract else {}
            z0, z1 = arc.get('start_z'), arc.get('end_z')
            matches = (
                rec['phase'] == 'body' and rec['command'] == 'G3' and
                rec['params'].get('P') == 1 and 'E' not in rec['params'] and
                'X' not in rec['params'] and 'Y' not in rec['params'] and
                one('z_hop_types') == 'Spiral Lift' and one('gcode_flavor') == 'marlin2' and
                retract is not None and hop is not None and e_mode == 'relative' and
                z0 is not None and z1 is not None and z1 > z0 and
                pre_retract is not None and pre_retract['command'] == 'G1' and
                set(pp) <= {'E', 'F'} and 'E' in pp and abs(pp['E'] + retract) < 1e-7 and
                plane_command is not None and plane_command['command'] == 'G17' and
                travel is not None and travel['command'] == 'G1' and 'E' not in tp and
                'X' in tp and 'Y' in tp and 'Z' in tp and abs(tp['Z'] - z1) < 1e-7 and
                descent is not None and descent['command'] == 'G1' and set(dp) <= {'Z', 'F'} and
                'Z' in dp and abs(z1 - dp['Z'] - hop) < 1e-7 and
                unretract is not None and unretract['command'] == 'G1' and set(up) <= {'E', 'F'} and
                'E' in up and abs(up['E'] - retract) < 1e-7)
            result.append({'line': rec['line'], 'original': rec['raw'],
                'classification': 'NON_DEPOSITING_HELICAL_Z_HOP_TRAVEL' if matches else 'UNKNOWN_OR_UNSUPPORTED_CONTEXT',
                'classification_basis': 'Spiral Lift metadata, non-E full-circle rising arc, retraction, travel, descent and unretraction' if matches else 'Required contextual evidence incomplete or contradictory',
                'previous_commands': [ref(x) for x in previous], 'subsequent_commands': [ref(x) for x in following],
                'start_xyz': ([*arc['start_xy'], z0] if arc.get('start_xy') is not None else None),
                'end_xyz': ([*arc['start_xy'], z1] if arc.get('start_xy') is not None else None),
                'source_e_mode': e_mode, 'source_logical_e_before': before_e,
                'source_logical_e_after': before_e if 'E' not in rec['params'] else field(),
                'commanded_arc_e_delta': 0 if 'E' not in rec['params'] else None,
                'physical_retraction_and_pressure': 'UNKNOWN',
                'source_commanded_retraction_mm': -pp['E'] if 'E' in pp and pp['E'] < 0 else None,
                'source_commanded_unretraction_mm': up.get('E'),
                'last_slicer_type_marker': last_type,
                'type_marker_note': 'Last TYPE marker is context only and does not label the travel arc.',
                'slicer_metadata': metadata,
                'target_behavior': 'DEPENDS_ON_FIRMWARE_PROFILE',
                'source_intended_turn_count': 'NOT_FORMALLY_PROVEN',
                'source_intent': 'spiral lift travel' if matches else 'UNRESOLVED',
                'target_trajectory_safety': 'UNRESOLVED_PHYSICAL_CLEARANCE'})
        if rec['phase'] in ('initialization', 'body') and rec['command']:
            observe(state, Line(rec['line'], rec['raw'], rec['command'], rec['params'], ''), assumptions)
    return result


def capability_requirements(records, machine_profile=None, contexts=None):
    requirements = {}
    def add(key, record):
        requirements.setdefault(key, []).append(record['line'])
    for rec in records:
        c, p = rec['command'], rec['params']
        if c == 'G17': add('CNC_WORKSPACE_PLANES', rec)
        if c in ('G2', 'G3'):
            add('ARC_SUPPORT', rec)
            if 'P' in p: add('ARC_P_CIRCLES', rec)
        if c == 'M73':
            add('M73_PROGRESS', rec)
            if 'L' in p: add('M73_L_LAYER', rec)
        if c == 'M413': add('M413_POWER_LOSS_RECOVERY', rec)
        if c == 'M420': add('M420_LEVELING_AND_VALID_MESH', rec)
        if c == 'M84': add('M84_AXIS_DISABLE', rec)
    reference = (machine_profile or {}).get('firmware_reference') or {}
    caps = reference.get('capabilities') or {}
    result = []
    for key, lines in sorted(requirements.items()):
        cap = caps.get(key)
        if isinstance(cap, dict) and type(cap.get('value')) is bool and cap.get('provenance'):
            status = 'SUPPORTED' if cap['value'] else 'UNKNOWN'
            if not cap['value'] and key == 'CNC_WORKSPACE_PLANES':
                status = 'IGNORED_WITH_WARNING'
            elif not cap['value'] and key == 'ARC_P_CIRCLES':
                classified = {c['line'] for c in (contexts or []) if c['classification'] == 'NON_DEPOSITING_HELICAL_Z_HOP_TRAVEL'}
                status = 'ACCEPTED_WITH_IGNORED_PARAMETER' if set(lines) <= classified else 'SEMANTICALLY_DIVERGENT_OR_UNKNOWN'
            result.append({'id': key, 'status': status, 'source_lines': lines,
                           'confirmed_configuration_value': cap['value'], 'provenance': cap['provenance'],
                           'exact_binary_source_revision_verified': False})
        else:
            result.append({'id': key, 'status': 'UNRESOLVED', 'source_lines': lines,
                           'installed_firmware_verified': False})
    return result


def software_bounds_analysis(records, entry_state, machine_profile):
    limits = (machine_profile or {}).get('coordinate_limits')
    if not isinstance(limits, dict) or limits.get('software_endstops_enabled') is not True:
        return {'status': 'UNRESOLVED', 'scope': 'source body logical coordinates', 'reason': 'M211 limits not supplied'}
    bounds = []
    for axis in ('x', 'y', 'z'):
        pair = limits.get(axis)
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2 or
                any(type(v) not in (int, float) or not math.isfinite(v) for v in pair) or pair[0] >= pair[1]):
            raise ValidationError('invalid M211 coordinate limits for %s' % axis)
        bounds.append(pair)
    state = json.loads(json.dumps(entry_state))
    diagnostics = []
    unknown_points = 0
    checked_points = 0
    def point(values, n, role):
        nonlocal checked_points, unknown_points
        if any(v is None for v in values):
            unknown_points += 1
        else:
            checked_points += 1
        for i, value in enumerate(values):
            if value is not None and not bounds[i][0] - 1e-9 <= value <= bounds[i][1] + 1e-9:
                diagnostics.append({'line': n, 'axis': 'XYZ'[i], 'value': value, 'role': role,
                                    'constraint': 'outside owner-reported M211 software endstop coordinates'})
    for rec in records:
        if rec['phase'] != 'body' or rec['command'] not in ('G0', 'G1', 'G2', 'G3', 'G17', 'G90', 'G91', 'G92', 'M82', 'M83', 'G21'):
            continue
        line = Line(rec['line'], rec['raw'], rec['command'], rec['params'], '')
        before = [state[a]['value'] for a in ('x', 'y', 'z')]
        spatial = line.command in ('G2', 'G3') or (line.command in ('G0', 'G1') and any(a in line.params for a in 'XYZ'))
        if spatial:
            point(before, rec['line'], 'start')
        if line.command in ('G2', 'G3') and before[0] is not None and before[1] is not None:
            radius = math.hypot(line.params.get('I', 0), line.params.get('J', 0))
            cx, cy = before[0] + line.params.get('I', 0), before[1] + line.params.get('J', 0)
            point([cx - radius, cy - radius, before[2]], rec['line'], 'arc_xy_extrema_min')
            point([cx + radius, cy + radius, before[2]], rec['line'], 'arc_xy_extrema_max')
        observe(state, line, set())
        if spatial:
            point([state[a]['value'] for a in ('x', 'y', 'z')], rec['line'], 'end')
    return {'status': 'FAIL' if diagnostics else 'CONDITIONAL',
            'scope': 'candidate source body logical coordinates only; no mesh-corrected or physical clearance check',
            'bounds_source': limits.get('source'), 'checked_complete_points': checked_points,
            'points_with_unknown_coordinates': unknown_points, 'violations': diagnostics,
            'note': 'Conditional on source-derived modes and coordinates; excludes startup, finalization, physical travel, mesh compensation and collision geometry.'}


def firmware_comparison(segments, machine_profile):
    reference = (machine_profile or {}).get('firmware_reference') or {}
    caps = reference.get('capabilities') or {}
    def value(key):
        cap = caps.get(key)
        return cap.get('value') if isinstance(cap, dict) and cap.get('provenance') else None
    if not (value('ARC_SUPPORT') is True and value('CNC_WORKSPACE_PLANES') is False and value('ARC_P_CIRCLES') is False):
        return {'status': 'UNRESOLVED', 'transformations_applied': False, 'proposals': [], 'arc_differences': []}
    proposals, differences = [], []
    for seg in segments:
        for rec in seg['records']:
            if rec['command'] == 'G17':
                proposals.append({'segment': seg['id'], 'source_line': rec['line'], 'original': rec['raw'],
                                  'behavior_classification': 'IGNORED_WITH_WARNING', 'severity': 'warning',
                                  'proposed_action': 'none_preserve_source_command', 'applied': False,
                                  'xy_geometry_equivalence': 'CONDITIONAL_FIXED_XY',
                                  'full_semantic_equivalence': 'NOT_ESTABLISHED',
                                  'reason': 'Fixed XY arc plane gives the same plane, but original G17 produces an unknown-command warning; host/protocol consequences are not proven equivalent.'})
        by_line = {g['line']: g for g in seg['geometry']['arc_xy_extrema']}
        contexts = {c['line']: c for c in seg.get('helix_contexts', [])}
        for rec in seg['records']:
            if rec['command'] not in ('G2', 'G3') or rec['params'].get('P') != 1:
                continue
            arc = by_line.get(rec['line'], {})
            start_z, end_z = arc.get('start_z'), arc.get('end_z')
            radius = arc.get('radius_mm')
            z_delta = end_z - start_z if start_z is not None and end_z is not None else None
            context = dict(contexts.get(rec['line'], {}))
            context['target_behavior'] = 'one full XY circle with Z rising to target; P ignored'
            is_travel = context.get('classification') == 'NON_DEPOSITING_HELICAL_Z_HOP_TRAVEL'
            differences.append({'segment': seg['id'], 'source_line': rec['line'], 'original': rec['raw'],
                                'behavior_classification': 'ACCEPTED_WITH_IGNORED_PARAMETER' if is_travel else 'SEMANTICALLY_DIVERGENT_OR_UNKNOWN',
                                'severity': 'warning' if is_travel else 'blocking', 'context': context,
                                'source_intent': 'SPIRAL_Z_HOP_TRAVEL' if is_travel else 'UNRESOLVED',
                                'source_intended_turn_count': 'NOT_FORMALLY_PROVEN',
                                'marlin_p_enabled_full_circle_turns': 2,
                                'target_reference_p_disabled_full_circle_turns': 1,
                                'start_z': start_z, 'end_z': end_z, 'center_xy': arc.get('center_xy'),
                                'start_xy': arc.get('start_xy'), 'radius_mm': radius,
                                'direction': 'clockwise' if rec['command'] == 'G2' else 'counterclockwise',
                                'ideal_helix_model': 'XY(theta) = center + rotate(start-center, sign*theta); Z(theta) = start_z + (end_z-start_z)*theta/total_sweep; sign=-1 for G2, +1 for G3',
                                'p_enabled_sweep_radians': 4 * math.pi, 'target_sweep_radians': 2 * math.pi,
                                'p_enabled_ideal_path_length_mm': math.hypot(radius * 4 * math.pi, z_delta) if radius is not None and z_delta is not None else None,
                                'target_ideal_path_length_mm': math.hypot(radius * 2 * math.pi, z_delta) if radius is not None and z_delta is not None else None,
                                'ideal_geometry_note': 'Analytic centerline only; firmware segmentation, feed limits, mesh, extrusion dynamics, and physical motion are not verified.',
                                'p_enabled_z_after_one_turn': ((start_z + end_z) / 2 if start_z is not None and end_z is not None else None),
                                'target_z_after_one_turn': end_z,
                                'commanded_e_parameter': rec['params'].get('E'),
                                'extrusion_interpretation': 'no E parameter; no commanded E-axis change' if 'E' not in rec['params'] else 'E distribution requires independent analysis',
                                'xy_envelope_equivalence': 'CONDITIONAL_SAME_CIRCLE',
                                'full_trajectory_and_timing_equivalence': 'NOT_ESTABLISHED', 'transformation_applied': False})
    p_records = [r for seg in segments for r in seg['records'] if r['command'] in ('G2', 'G3') and 'P' in r['params']]
    classified = len(p_records) == len(differences) and all(d['behavior_classification'] == 'ACCEPTED_WITH_IGNORED_PARAMETER' for d in differences)
    return {'status': 'ACCEPTED_WITH_WARNINGS' if classified else 'UNRESOLVED_OR_DIVERGENT',
            'transformations_applied': False, 'proposals': proposals,
            'arc_differences': differences,
            'g17_host_warning_handling': 'UNVERIFIED',
            'target_trajectory_safety': 'UNRESOLVED_PHYSICAL_CLEARANCE',
            'reference_branch': reference.get('branch'), 'reference_branch_observed_commit': reference.get('branch_observed_commit'),
            'reference_commit': reference.get('commit'), 'reference_commit_role': 'owner-confirmed derivative configuration reference; not branch tip or binary proof',
            'orca_writer_evidence': 'https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.3.1/src/libslic3r/GCodeWriter.cpp',
            'exact_binary_revision_verified': False}


def analyze_segment(segment_id, path, machine_profile=None):
    with Path(path).open('rb') as source:
        raw = source.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValidationError('%s: source exceeds size limit' % segment_id)
    if machine_profile is not None or len(raw) > 2 * 1024 * 1024:
        return _analyze_segment(segment_id, path, raw, machine_profile)
    try:
        result = deepcopy(_cached_segment(str(Path(path)), sha(raw), raw))
    except ValidationError as exc:
        message = str(exc)
        raise ValidationError(segment_id + message[len('source'):] if message.startswith('source:') else message) from exc
    result['id'] = segment_id
    return result


@lru_cache(maxsize=4)
def _cached_segment(path, digest, raw):
    return _analyze_segment('source', path, raw, None)


def _analyze_segment(segment_id, path, raw, machine_profile):
    try:
        text = raw.decode('utf-8')
        lines = parse(text)
        evidence = inspect(text)
    except (UnicodeError, ValidationError) as exc:
        raise ValidationError('%s: %s' % (segment_id, exc)) from exc
    if evidence.proposed_body_end is None:
        raise ValidationError('%s: no candidate end boundary; explicit review required' % segment_id)
    start, end = evidence.proposed_startup_end, evidence.proposed_body_end
    records = []
    init_assumptions, body_assumptions = set(), set()
    state = initial_state()
    entry = None
    layer_index = 0
    geometry = {'linear_xy_moves': 0, 'positive_e_xy_candidates': 0, 'unknown_candidate_z_lines': [],
                'full_circle_arcs': 0, 'unknown_arc_start_lines': [],
                'arc_xy_extrema': [], 'bounds_validation': 'UNRESOLVED'}
    for line in lines:
        n = line.number
        phase = ('header' if n < evidence.executable_start else
                 'initialization' if n <= start else 'body' if n <= end else
                 'finalization' if n <= evidence.executable_end else 'trailing_metadata')
        if phase in ('header', 'trailing_metadata') and line.command is not None:
            raise ValidationError('%s: line %d: executable command outside executable block' % (segment_id, n))
        try:
            require_shape(line, phase)
        except ValidationError as exc:
            raise ValidationError('%s: %s' % (segment_id, exc)) from exc
        record = {'line': n, 'raw': line.raw, 'phase': phase,
                  'command': line.command, 'params': line.params}
        records.append(record)
        if phase == 'initialization':
            observe(state, line, init_assumptions)
        elif phase == 'body':
            if n in evidence.layer_lines:
                layer_index += 1
            if entry is None:
                # Source-derived state is conditional on executing startup successfully.
                entry = json.loads(json.dumps(state))
            if line.command in ('G0', 'G1') and ('X' in line.params or 'Y' in line.params):
                geometry['linear_xy_moves'] += 1
            if line.command in ('G2', 'G3'):
                x, y = state['x']['value'], state['y']['value']
                geometry['full_circle_arcs'] += 1
                if x is None or y is None:
                    geometry['unknown_arc_start_lines'].append(n)
                else:
                    radius = math.hypot(line.params.get('I', 0), line.params.get('J', 0))
                    cx, cy = x + line.params.get('I', 0), y + line.params.get('J', 0)
                    start_z = state['z']['value']
                    mode = state['xyz_mode']['value']
                    end_z = line.params.get('Z', start_z) if mode == 'absolute' else (start_z + line.params.get('Z', 0) if mode == 'relative' and start_z is not None else None)
                    geometry['arc_xy_extrema'].append({'line': n, 'min': [cx - radius, cy - radius],
                                                        'max': [cx + radius, cy + radius], 'center_xy': [cx, cy], 'radius_mm': radius,
                                                        'start_xy': [x, y], 'start_z': start_z, 'end_z': end_z,
                                                        'capability': 'ARC_P_CIRCLES' if 'P' in line.params else 'ARC_SUPPORT'})
            observe(state, line, body_assumptions)
            if (line.command in ('G0', 'G1') and line.params.get('E', 0) > 0 and
                    ('X' in line.params or 'Y' in line.params) and state['e_mode']['value'] == 'relative'):
                geometry['positive_e_xy_candidates'] += 1
                z = state['z']['value']
                if z is None:
                    geometry['unknown_candidate_z_lines'].append(n)
                elif not layer_index or abs(z - evidence.layer_z[layer_index - 1]) > 1e-6:
                    raise ValidationError('%s: line %d: positive-E XY motion Z disagrees with layer marker' % (segment_id, n))
    if entry is None:
        raise ValidationError('%s: empty body' % segment_id)
    # All firmware and physical settings are source requirements, not verified state.
    contract = {'source_derived_entry_state': entry, 'conditional_exit_state': state,
                'required_entry_state': {'xyz_mode': entry['xyz_mode']['value'],
                    'e_mode': entry['e_mode']['value'], 'units': entry['units']['value'],
                    'coordinates': {'x': None, 'y': None, 'z': None},
                    'mesh': entry['mesh'], 'thermal_targets': {'hotend': entry['hotend_target_c']['value'], 'bed': entry['bed_target_c']['value']},
                    'feed_mm_min': entry['feed_mm_min']['value'], 'fan_pwm': entry['fan_pwm']['value'],
                    'acceleration': entry['acceleration']['value'], 'motion_limits': entry['motion_limits']['value'],
                    'speed_percent': entry['speed_percent']['value'], 'flow_percent': entry['flow_percent']['value'],
                    'retraction_balance': None, 'physically_verified': False},
                'initialization_assumptions': sorted(init_assumptions),
                'body_assumptions': sorted(body_assumptions),
                'unresolved': ['initial XYZ coordinates and homing outcome', 'initial physical retraction and pressure',
                    'thermal readiness and mesh validity', 'machine travel limits and obstacle clearance',
                    'entry-state reconciliation and prior segment effects'],
                'continuity_verified': False}
    geometry['software_endstop_analysis'] = software_bounds_analysis(records, entry, machine_profile)
    contexts = helix_contexts(records, geometry)
    requirements = capability_requirements(records, machine_profile, contexts)
    firmware_status = 'FAIL' if any(r['status'] in ('UNKNOWN', 'SEMANTICALLY_DIVERGENT_OR_UNKNOWN') and r.get('confirmed_configuration_value') is False for r in requirements) else 'CONDITIONAL'
    return {'id': segment_id, 'source': {'name': Path(path).name, 'sha256': sha(raw), 'bytes': len(raw)},
            'adapter': 'orca', 'source_boundaries': asdict(evidence),
            'boundary_status': 'CANDIDATE_REQUIRES_REVIEW', 'records': records, 'state_contract': contract,
            'firmware_requirements': requirements, 'geometry': geometry, 'helix_contexts': contexts,
            'analysis_status': 'CONDITIONAL',
            'validation': {'source_integrity': 'PASS', 'syntax_and_command_shapes': 'PASS',
                           'conditional_state': 'CONDITIONAL', 'layer_and_geometry': 'CONDITIONAL',
                           'firmware_compatibility': firmware_status, 'physical_state': 'UNRESOLVED'}}


def job_sequence(segments):
    checkpoints, sequence = [], []
    sequence.append({'kind': 'source_range', 'role': 'initialization', 'segment': 's1',
                     'start': segments[0]['source_boundaries']['executable_start'],
                     'end': segments[0]['source_boundaries']['proposed_startup_end']})
    for i, segment in enumerate(segments):
        sid = segment['id']
        b = segment['source_boundaries']
        insertion = b['insertion_after_line']
        sequence.append({'kind': 'source_range', 'role': 'body_before_insertion', 'segment': sid,
                         'start': b['proposed_startup_end'] + 1, 'end': insertion})
        cp = {'id': 'insert_%d' % (i + 1), 'type': 'insertion', 'segment': sid,
              'after_source_line': insertion, 'status': 'SYMBOLIC_UNRESOLVED'}
        checkpoints.append(cp)
        sequence.append({'kind': 'checkpoint', 'id': cp['id']})
        sequence.append({'kind': 'source_range', 'role': 'body_after_insertion', 'segment': sid,
                         'start': insertion + 1, 'end': b['proposed_body_end']})
        if i < len(segments) - 1:
            cp = {'id': 'reposition_%d' % (i + 1), 'type': 'reposition', 'segment': sid,
                  'after_source_line': b['proposed_body_end'], 'status': 'SYMBOLIC_UNRESOLVED'}
            checkpoints.append(cp)
            sequence.append({'kind': 'checkpoint', 'id': cp['id']})
            transition = symbolic_transition({'physically_verified': False})
            transition.update({'kind': 'transition', 'from_segment': sid,
                               'to_segment': segments[i + 1]['id'],
                               'required_state_reconciliation': {'exit_contract': sid,
                                                                 'entry_contract': segments[i + 1]['id']},
                               'human_confirmation_required': True})
            sequence.append(transition)
    last = segments[-1]
    sequence.append({'kind': 'source_range', 'role': 'finalization', 'segment': last['id'],
                     'start': last['source_boundaries']['proposed_body_end'] + 1,
                     'end': last['source_boundaries']['executable_end']})
    return checkpoints, sequence


def build_job(paths, machine_profile=None):
    """Produce a deterministic non-executable IR and integrity-bound manifest/report."""
    if machine_profile is None:
        machine_profile = {'printer': None, 'nominal_build_volume_mm': None, 'coordinate_limits': None,
                           'physical_travel_bounds': None, 'service_zones': None, 'physically_verified': False}
    if not isinstance(machine_profile, dict) or machine_profile.get('physically_verified') is not False:
        raise ValidationError('machine profile must explicitly be unverified')
    reference = machine_profile.get('firmware_reference')
    if reference is not None:
        if not isinstance(reference, dict) or not isinstance(reference.get('capabilities'), dict):
            raise ValidationError('firmware reference must contain a capability object')
        for key, cap in reference['capabilities'].items():
            if (not isinstance(key, str) or not isinstance(cap, dict) or type(cap.get('value')) is not bool or
                    not isinstance(cap.get('provenance'), list) or not cap['provenance'] or
                    any(not isinstance(v, str) or not v for v in cap['provenance'])):
                raise ValidationError('firmware capability requires a boolean value and explicit provenance')
    if not 2 <= len(paths) <= MAX_SEGMENTS:
        raise ValidationError('between two and sixteen sources are required')
    if sum(Path(path).stat().st_size for path in paths) > MAX_JOB_SOURCE_BYTES:
        raise ValidationError('combined sources exceed conditional IR size limit')
    segments = [analyze_segment('s%d' % (i + 1), path, machine_profile) for i, path in enumerate(paths)]
    if sum(s['source']['bytes'] for s in segments) > MAX_JOB_SOURCE_BYTES:
        raise ValidationError('combined sources exceed conditional IR size limit')
    checkpoints, sequence = job_sequence(segments)
    requirements = [{'segment': s['id'], **r} for s in segments for r in s['firmware_requirements']]
    comparison = firmware_comparison(segments, machine_profile)
    bounds_results = [s['geometry']['software_endstop_analysis']['status'] for s in segments]
    bounds_status = 'FAIL' if 'FAIL' in bounds_results else ('CONDITIONAL' if all(x == 'CONDITIONAL' for x in bounds_results) else 'UNRESOLVED')
    firmware_status = 'FAIL' if comparison['status'] == 'UNRESOLVED_OR_DIVERGENT' else ('CONDITIONAL' if comparison['status'] == 'ACCEPTED_WITH_WARNINGS' else 'UNRESOLVED')
    blockers = [
        {'code': 'INSTALLED_FIRMWARE_UNVERIFIED', 'detail': 'Some installed firmware behaviors and exact binary source revision remain unverified.'},
        {'code': 'SOURCE_BOUNDARIES_UNREVIEWED', 'detail': 'Layer and finalization boundaries are candidates and require review.'},
        {'code': 'STARTUP_STATE_UNKNOWN', 'detail': 'Initial coordinate and extrusion modes are not established before startup motion.'},
        {'code': 'MACHINE_ENVELOPE_UNVERIFIED', 'detail': 'Physical travel, service-zone clearance and homing position remain unverified; M211 software endstops are distinct.'},
        {'code': 'STATE_RECONCILIATION_UNRESOLVED', 'detail': 'Segment contracts have not been reconciled through an executable transition.'},
        {'code': 'TRANSITION_GEOMETRY_UNRESOLVED', 'detail': 'Fabric alignment, advance, anchors, parking and clearance remain unresolved.'},
        {'code': 'OBSTACLE_CLEARANCE_UNVERIFIED', 'detail': 'Previously printed geometry, fabric, fixtures and toolhead have not been physically verified.'},
        {'code': 'NO_RUNTIME_CHECKPOINT_GATING', 'detail': 'No runtime execution or checkpoint gating is implemented.'}]
    if firmware_status == 'FAIL':
        blockers.append({'code': 'TARGET_FIRMWARE_INCOMPATIBLE', 'detail': 'An ignored arc parameter lacks sufficient source-context evidence to establish target command semantics.'})
    if bounds_status == 'FAIL':
        blockers.append({'code': 'SOFTWARE_ENDSTOP_VIOLATION', 'detail': 'At least one conditionally modeled source-body coordinate or arc extremum is outside the owner-reported M211 limits.'})
    dimensions = {
        'source_integrity': 'PASS', 'syntax_and_command_shapes': 'PASS',
        'command_semantics': 'CONDITIONAL', 'conditional_segment_analysis': 'CONDITIONAL',
        'segment_geometry': 'CONDITIONAL', 'machine_bounds': bounds_status,
        'firmware_compatibility': firmware_status, 'state_reconciliation': 'UNRESOLVED',
        'transition_geometry': 'UNRESOLVED', 'physical_obstacle_clearance': 'UNRESOLVED',
        'live_execution_eligibility': 'FAIL'}
    firmware_evidence = {'compiler_understands': ['G17', 'XY_FULL_CIRCLE_G2_G3', 'G2_G3_P_CIRCLES'],
                         'installed_build': machine_profile.get('installed_firmware_build'),
                         'installed_capabilities_owner_confirmed': bool((machine_profile.get('firmware_reference') or {}).get('capabilities')),
                         'installed_binary_capabilities_cryptographically_verified': False,
                         'capability_provenance_note': 'Owner-confirmed configuration reference, not cryptographic proof of the installed binary source revision.' if machine_profile.get('firmware_reference') else 'Installed firmware capabilities unverified.',
                         'owner_confirmed_reference': machine_profile.get('firmware_reference'),
                         'local_reference': {'identifier': (machine_profile.get('firmware_reference') or {}).get('branch', 'Marlin_c14_octoprint'),
                                             'observed_commit': (machine_profile.get('firmware_reference') or {}).get('branch_observed_commit'), 'arc_support': True,
                                             'cnc_workspace_planes': False, 'arc_p_circles': False,
                                             'is_installed_firmware': None,
                                             'g17_when_disabled': 'not dispatched as workspace-plane command',
                                             'p_when_disabled': 'P circle count is not read; zero extra circles',
                                             'reference_only': True}}
    ir = {'ir_schema_version': 1, 'kind': 'NON_EXECUTABLE_CONTINUOUS_JOB_IR',
          'compiler_version': '0.0.1', 'executable': False, 'live_print_approved': False,
          'notice': 'NON-EXECUTABLE CONDITIONAL ANALYSIS; NOT APPROVED FOR LIVE PRINTING',
          'machine_profile': machine_profile, 'segments': segments, 'sequence': sequence, 'checkpoints': checkpoints,
          'firmware_requirements': requirements, 'firmware_evidence': firmware_evidence, 'firmware_comparison': comparison, 'validation_dimensions': dimensions,
          'execution_blockers': blockers,
          'omission_policy': 'All original source lines are retained as references. The proposed sequence excludes duplicate initialization and intermediate finalization; these ranges remain in source records and are not validated as executable.'}
    report = {'schema_version': 1, 'result': 'CONDITIONAL', 'executable': False,
              'live_print_approved': False, 'dimensions': dimensions, 'execution_blockers': blockers,
              'firmware_requirements': requirements, 'firmware_evidence': firmware_evidence, 'firmware_comparison': comparison, 'machine_profile': machine_profile,
              'source_analysis': [{'segment': s['id'], 'result': s['analysis_status'],
                                   'boundary_status': s['boundary_status'], 'dimensions': s['validation'],
                                   'assumptions': s['state_contract']['initialization_assumptions'] + s['state_contract']['body_assumptions'],
                                   'unresolved': s['state_contract']['unresolved']} for s in segments],
              'note': 'Manifest integrity does not establish physical safety, firmware compatibility or continuous machine state.'}
    ir_bytes, report_bytes = canonical(ir), canonical(report)
    manifest = {'schema_version': 3, 'kind': 'NON_EXECUTABLE_IR_MANIFEST', 'compiler_version': '0.0.1',
                'executable': False, 'live_print_approved': False, 'validation_status': 'CONDITIONAL',
                'artifact': {'name': 'continuous-job.ir.json', 'sha256': sha(ir_bytes)},
                'validation_report': {'name': 'validation.json', 'sha256': sha(report_bytes)},
                'segments': [{'id': s['id'], 'source': s['source'], 'adapter': s['adapter'],
                              'source_boundaries': s['source_boundaries'], 'boundary_status': s['boundary_status']} for s in segments],
                'checkpoints': checkpoints, 'firmware_requirements': requirements, 'firmware_evidence': firmware_evidence, 'firmware_comparison': comparison, 'machine_profile': machine_profile,
                'transition_status': 'UNRESOLVED', 'execution_blockers': blockers}
    manifest_bytes = canonical(manifest)
    validate_ir_manifest(json.loads(manifest_bytes), ir_bytes, report_bytes, paths)
    return ir_bytes, manifest_bytes, report_bytes


def validate_ir_manifest(manifest, ir_bytes, report_bytes, paths):
    def check(condition, message):
        if not condition:
            raise ValidationError('IR manifest: ' + message)
    check(isinstance(manifest, dict) and type(manifest.get('schema_version')) is int and manifest['schema_version'] == 3, 'unsupported schema')
    check(isinstance(ir_bytes, bytes) and isinstance(report_bytes, bytes), 'artifacts must be bytes')
    check(manifest.get('compiler_version') == '0.0.1', 'invalid compiler version')
    check(manifest.get('kind') == 'NON_EXECUTABLE_IR_MANIFEST' and manifest.get('executable') is False and
          manifest.get('live_print_approved') is False and manifest.get('validation_status') == 'CONDITIONAL', 'invalid execution status')
    check(isinstance(manifest.get('artifact'), dict) and manifest['artifact'].get('name') == 'continuous-job.ir.json' and manifest['artifact'].get('sha256') == sha(ir_bytes), 'IR hash mismatch')
    check(isinstance(manifest.get('validation_report'), dict) and manifest['validation_report'].get('name') == 'validation.json' and manifest['validation_report'].get('sha256') == sha(report_bytes), 'report hash mismatch')
    try:
        ir, report = json.loads(ir_bytes), json.loads(report_bytes)
    except (ValueError, UnicodeError) as exc:
        raise ValidationError('IR manifest: invalid JSON') from exc
    check(isinstance(ir, dict) and isinstance(report, dict), 'invalid artifact or report object')
    check(type(ir.get('ir_schema_version')) is int and ir['ir_schema_version'] == 1 and
          ir.get('compiler_version') == manifest['compiler_version'], 'unsupported IR version')
    check(ir.get('kind') == 'NON_EXECUTABLE_CONTINUOUS_JOB_IR' and ir.get('executable') is False and
          ir.get('live_print_approved') is False, 'invalid IR kind or approval')
    check(type(report.get('schema_version')) is int and report['schema_version'] == 1 and
          report.get('result') == 'CONDITIONAL' and report.get('executable') is False and
          report.get('live_print_approved') is False, 'invalid report')
    segs, ir_segments = manifest.get('segments'), ir.get('segments')
    check(isinstance(segs, list) and isinstance(ir_segments, list) and len(segs) == len(paths) == len(ir_segments) and 2 <= len(segs) <= MAX_SEGMENTS, 'invalid segment count')
    for i, (segment, ir_seg, path) in enumerate(zip(segs, ir_segments, paths), 1):
        sid = 's%d' % i
        check(isinstance(segment, dict) and isinstance(ir_seg, dict), 'invalid segment object')
        check(segment.get('id') == sid and ir_seg.get('id') == sid, 'invalid segment reference or order')
        with Path(path).open('rb') as f:
            raw = f.read(MAX_SOURCE_BYTES + 1)
        source = segment.get('source')
        check(isinstance(source, dict) and len(raw) <= MAX_SOURCE_BYTES and source.get('sha256') == sha(raw) and
              source == ir_seg.get('source') and source.get('name') == Path(path).name, 'source integrity mismatch')
        original = raw.decode('utf-8').splitlines()
        records = ir_seg.get('records')
        check(isinstance(records, list) and len(records) == len(original), 'incomplete source provenance')
        check(all(isinstance(r, dict) and r.get('line') == n and r.get('raw') == text
                  for n, (r, text) in enumerate(zip(records, original), 1)), 'source line provenance mismatch')
        check(segment.get('adapter') == ir_seg.get('adapter') and segment.get('adapter') is not None and
              segment.get('source_boundaries') == ir_seg.get('source_boundaries') and
              segment.get('boundary_status') == ir_seg.get('boundary_status'), 'boundary mismatch')
        expected_segment = json.loads(canonical(analyze_segment(sid, path, manifest.get('machine_profile'))))
        check(ir_seg == expected_segment, 'source analysis or provenance mismatch for ' + sid)
    expected_checkpoints, expected_sequence = job_sequence(ir_segments)
    check(manifest.get('checkpoints') == ir.get('checkpoints') == expected_checkpoints and ir.get('sequence') == expected_sequence, 'checkpoint or sequence mismatch')
    check(manifest.get('firmware_requirements') == ir.get('firmware_requirements') == report.get('firmware_requirements'), 'firmware requirements mismatch')
    check(manifest.get('firmware_evidence') == ir.get('firmware_evidence') == report.get('firmware_evidence'), 'firmware evidence mismatch')
    check(manifest.get('firmware_comparison') == ir.get('firmware_comparison') == report.get('firmware_comparison'), 'firmware comparison mismatch')
    machine = manifest.get('machine_profile')
    check(isinstance(machine, dict) and machine.get('physically_verified') is False and
          machine == ir.get('machine_profile') == report.get('machine_profile'), 'invalid machine profile')
    check(manifest.get('execution_blockers') == ir.get('execution_blockers') == report.get('execution_blockers'), 'execution blockers mismatch')
    check(manifest.get('transition_status') == 'UNRESOLVED' and ir.get('validation_dimensions') == report.get('dimensions'), 'invalid transition or validation status')
    dims = report['dimensions']
    comparison = firmware_comparison(ir_segments, machine)
    check(ir.get('firmware_comparison') == comparison, 'incorrect derived firmware comparison')
    expected_firmware = 'FAIL' if comparison['status'] == 'UNRESOLVED_OR_DIVERGENT' else ('CONDITIONAL' if comparison['status'] == 'ACCEPTED_WITH_WARNINGS' else 'UNRESOLVED')
    check(dims.get('firmware_compatibility') == expected_firmware and dims.get('state_reconciliation') == 'UNRESOLVED' and
          dims.get('transition_geometry') == 'UNRESOLVED' and dims.get('physical_obstacle_clearance') == 'UNRESOLVED' and
          dims.get('live_execution_eligibility') == 'FAIL', 'invalid safety dimensions')
    required_blockers = {'INSTALLED_FIRMWARE_UNVERIFIED', 'SOURCE_BOUNDARIES_UNREVIEWED', 'STARTUP_STATE_UNKNOWN',
                         'MACHINE_ENVELOPE_UNVERIFIED', 'STATE_RECONCILIATION_UNRESOLVED', 'TRANSITION_GEOMETRY_UNRESOLVED',
                         'OBSTACLE_CLEARANCE_UNVERIFIED', 'NO_RUNTIME_CHECKPOINT_GATING'}
    if expected_firmware == 'FAIL':
        required_blockers.add('TARGET_FIRMWARE_INCOMPATIBLE')
    bounds_results = [seg['geometry']['software_endstop_analysis']['status'] for seg in ir_segments]
    expected_bounds = 'FAIL' if 'FAIL' in bounds_results else ('CONDITIONAL' if all(x == 'CONDITIONAL' for x in bounds_results) else 'UNRESOLVED')
    check(dims.get('machine_bounds') == expected_bounds, 'incorrect software endstop status')
    check(dims == {'source_integrity': 'PASS', 'syntax_and_command_shapes': 'PASS',
                   'command_semantics': 'CONDITIONAL', 'conditional_segment_analysis': 'CONDITIONAL',
                   'segment_geometry': 'CONDITIONAL', 'machine_bounds': expected_bounds,
                   'firmware_compatibility': expected_firmware, 'state_reconciliation': 'UNRESOLVED',
                   'transition_geometry': 'UNRESOLVED', 'physical_obstacle_clearance': 'UNRESOLVED',
                   'live_execution_eligibility': 'FAIL'}, 'incorrect validation dimensions')
    if expected_bounds == 'FAIL':
        required_blockers.add('SOFTWARE_ENDSTOP_VIOLATION')
    check(isinstance(ir.get('execution_blockers'), list) and
          len(ir['execution_blockers']) == len(required_blockers) and
          all(isinstance(b, dict) and isinstance(b.get('detail'), str) and b['detail'] for b in ir['execution_blockers']) and
          {b.get('code') for b in ir['execution_blockers']} == required_blockers, 'missing execution blockers')
    expected_analysis = [{'segment': s['id'], 'result': s['analysis_status'],
                          'boundary_status': s['boundary_status'], 'dimensions': s['validation'],
                          'assumptions': s['state_contract']['initialization_assumptions'] + s['state_contract']['body_assumptions'],
                          'unresolved': s['state_contract']['unresolved']} for s in ir_segments]
    check(report.get('source_analysis') == expected_analysis, 'source analysis report mismatch')
    check(ir.get('firmware_evidence', {}).get('installed_build') == machine.get('installed_firmware_build') and
          ir['firmware_evidence'].get('owner_confirmed_reference') == machine.get('firmware_reference') and
          ir['firmware_evidence'].get('installed_capabilities_owner_confirmed') == bool((machine.get('firmware_reference') or {}).get('capabilities')) and
          ir['firmware_evidence'].get('installed_binary_capabilities_cryptographically_verified') is False, 'invalid firmware verification state')
    derived_requirements = [{'segment': s['id'], **r} for s in ir_segments for r in s['firmware_requirements']]
    check(ir['firmware_requirements'] == derived_requirements, 'incorrect derived firmware requirements')
    return True
