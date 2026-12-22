"""Prepare reviewable compilation artifacts using the existing compiler."""
import json
import math
import base64
import binascii
from pathlib import Path

from .core.conditional import analyze_segment
from .core.parser import ValidationError
from .dry_run import compile_dry_run
from .layout import propose
from .virtual_compiler import compile_virtual
from .geometry_workflow import plan as geometry_plan, assembly_svg


def preview(paths, config):
    axis = config.get('transport_axis')
    width = config.get('fabric_width_mm')
    if axis not in ('X', 'Y') or type(width) not in (int, float) or not math.isfinite(width) or width <= 0:
        raise ValidationError('choose a transport axis and positive fabric width')
    transitions = config.get('transitions')
    if not isinstance(transitions, list) or len(transitions) != len(paths) - 1:
        raise ValidationError('provide one seam configuration for every transition')
    calculated = []
    for transition in transitions:
        if not isinstance(transition, dict):
            raise ValidationError('invalid transition configuration')
        a, b, gap = transition.get('exit_xy'), transition.get('entry_xy'), transition.get('gap_mm')
        if (not isinstance(a, list) or len(a) != 2 or not isinstance(b, list) or len(b) != 2 or
                any(type(v) not in (int, float) or not math.isfinite(v) for v in a + b) or
                type(gap) not in (int, float) or not math.isfinite(gap) or gap < 0):
            raise ValidationError('each transition needs finite XY anchors and a nonnegative clearance')
        index = 0 if axis == 'X' else 1
        delta = [b[i] - a[i] for i in range(2)]
        delta[index] += transition.get('gap_direction', config.get('gap_direction', -1)) * gap
        if 'displacement_xy_mm' in transition:
            delta = transition['displacement_xy_mm']
            if not isinstance(delta, list) or len(delta) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in delta):
                raise ValidationError('fabric displacement must be finite XY coordinates')
        calculated.append({'displacement_xy_mm': delta, 'physically_verified': False})
    planned = geometry_plan(paths, config) if 'plate_width_mm' in config else None
    if planned:
        report = {'kind': 'CONDITIONAL_LAYOUT', 'live_print_approved': False,
                  'plate_mm': planned['plate'],
                  'segments': [{k: v for k, v in geometry.items() if k != '_paths'} for geometry in planned['geometry']],
                  'unresolved': ['physical transition and clearance remain unverified']}
        svg = assembly_svg(planned)
    else:
        report, svg = propose(paths)
    for i, path in enumerate(paths):
        segment = planned['segments'][i] if planned else analyze_segment('s%d' % (i + 1), path)
        thumbnails = segment['source_boundaries']['thumbnails']
        if not thumbnails:
            continue
        thumb = thumbnails[0]
        records = segment['records'][thumb['start_line']:thumb['end_line'] - 1]
        payload = ''.join(r['raw'].lstrip('; ').strip() for r in records)
        if len(payload) > 4 * 1024 * 1024:
            continue
        try:
            raw = base64.b64decode(payload, validate=True)
        except (ValueError, binascii.Error):
            continue
        if raw.startswith(b'\x89PNG\r\n\x1a\n'):
            mime = 'image/png'
        elif raw.startswith(b'\xff\xd8\xff'):
            mime = 'image/jpeg'
        else:
            continue
        report['segments'][i]['thumbnail'] = 'data:%s;base64,%s' % (mime, payload)
    report.update(fabric_width_mm=width, transport_axis=axis, transitions=calculated)
    if planned:
        report['candidate_marks'] = planned['marks']
        report['transitions'] = [{'displacement_xy_mm': d, 'physically_verified': False}
                                 for d in planned['displacements']]
    return report, svg


def compile_job(paths, names, config, dry_run=False):
    if len(paths) != len(names) or len(paths) < 2:
        raise ValidationError('select at least two source files')
    if config.get('manual_alignment') is True:
        return compile_manual(paths, names, config, dry_run)
    geometry, svg = preview(paths, config)
    if 'plate_width_mm' in config:
        planned = geometry_plan(paths, config)
        compiler = {'environment': 'REAL_SOURCE_VIRTUAL', 'pause_motion_owner': 'host_scripts',
                    'pause_scripts_reviewed_for_virtual': True,
                    'limits': config['limits'], 'parking_xy': config['parking_xy'],
                    'z_lift_mm': config['z_lift_mm'], 'marks': planned['marks'],
                    'excluded_rectangles': planned['exclusions'],
                    'retract_mm': planned['settings']['retraction_length'],
                    'mark_z_mm': planned['settings']['initial_layer_print_height'],
                    'derive_entry_travel': True,
                    'xy_feedrate': config.get('xy_feedrate', 3000),
                    'z_feedrate': config.get('z_feedrate', 600),
                    'dry_run_z_offset_mm': config.get('dry_run_z_offset_mm', 10)}
        if 'home_xyz' in config:
            compiler['home_xyz'] = config['home_xyz']
        if (len(paths) == 2 and config['transport_axis'] == 'Y' and
                abs(planned['displacements'][0][0]) < 1e-9 and
                abs(planned['displacements'][0][1] - (config['transitions'][0]['entry_xy'][1] -
                    config['transitions'][0]['exit_xy'][1] - config['transitions'][0]['gap_mm'])) < 1e-9 and
                config['transitions'][0].get('gap_direction', config.get('gap_direction', -1)) == -1):
            compiler.update(fabric_width_provisional_mm=config['fabric_width_mm'],
                            fabric_center_x_mm=config['fabric_center_mm'],
                            seam_anchors={'part1': config['transitions'][0]['exit_xy'],
                                          'part2': config['transitions'][0]['entry_xy']},
                            seam_gap_centerline_mm=config['transitions'][0]['gap_mm'])
    else:
        compiler = dict(config['compiler'])
    compiler['observer_markers'] = True
    job, report = compile_virtual(paths, compiler)
    if not config.get('pause_scripts_reviewed'):
        report['unresolved'].append('Host pause and resume scripts are not reviewed; parking and restoration are assumed for offline review only.')
    if not config.get('limits_verified'):
        report['unresolved'].append('Configured travel limits are unverified; this candidate is not approved for printing.')
    if config.get('printer_configuration'):
        report['printer_configuration'] = config['printer_configuration']
        if config['printer_configuration']['startup_service_extensions']:
            report['unresolved'].append('Source startup uses coordinates outside nominal profile bounds; the expanded simulation envelope and assumed origin home position are not verified machine limits or service zones.')
    if 'plate_width_mm' not in config:
        report['unresolved'].append('legacy seam settings are preview-only')
    else:
        report['assembly'] = {'transitions': geometry['transitions'], 'marks': planned['marks'],
                              'interpretation': 'Manual fabric translation in XY; source print trajectories are unchanged. Align corresponding mark endpoints.',
                              'physical_clearance_verified': False}
    metadata = ''.join('; OCP SOURCE_NAME %d %s\n' % (i, json.dumps(Path(name).name, ensure_ascii=True))
                       for i, name in enumerate(names, 1)).encode('ascii')
    if 'plate_width_mm' in config:
        metadata += b'; OCP REVIEW ONLY - MANUAL FABRIC TRANSLATION; ORIGINAL PRINT TRAJECTORIES UNCHANGED\n'
        if config.get('printer_configuration'):
            metadata += ('; OCP PRINTER_CONFIGURATION %s\n' % json.dumps(config['printer_configuration'], sort_keys=True, separators=(',', ':'))).encode('ascii')
        for i, transition in enumerate(geometry['transitions'], 1):
            metadata += ('; OCP FABRIC_TRANSITION %d %s\n' %
                         (i, json.dumps(transition, sort_keys=True, separators=(',', ':')))).encode('ascii')
        metadata += b'; OCP ALIGN CORRESPONDING MARK ENDPOINTS; PHYSICAL CLEARANCE AND HOST SCRIPTS UNVERIFIED\n'
    total_line = ('; OCP TOTAL_LAYERS %d\n' % report['layers']).encode('ascii')
    job = job.replace(total_line, total_line + metadata, 1)
    import hashlib
    report['sha256'] = hashlib.sha256(job).hexdigest()
    result = {'job': job, 'report': report, 'geometry': geometry, 'svg': svg}
    if dry_run:
        result['dry_run'], result['dry_run_report'] = compile_dry_run(job, compiler)
    return result


def compile_manual(paths, names, config, dry_run=False):
    """Compile original segment bodies for manual fabric alignment."""
    from .layout import extract
    from .geometry_workflow import _setting
    import hashlib

    segments = [analyze_segment('s%d' % (i + 1), path) for i, path in enumerate(paths)]
    geometries = [extract(segment) for segment in segments]
    for index, geometry in enumerate(geometries):
        bounds = geometry['bounds_centerline_mm']
        if not bounds or geometry['unresolved_moves']:
            raise ValidationError('segment %d deposited geometry cannot be verified' % (index + 1))
        for axis in range(3):
            lo, hi = config['limits'][axis]
            if bounds[axis][0] < lo or bounds[axis][1] > hi:
                raise ValidationError('segment %d exceeds the printer envelope' % (index + 1))
    try:
        retract = _setting(segments[0], 'retraction_length')
    except ValidationError:
        # Infer the normal source retraction only from extrusion-only body moves.
        values = [-rec['params']['E'] for rec in segments[0]['records']
                  if rec['phase'] == 'body' and rec['command'] in ('G0', 'G1')
                  and 'E' in rec['params'] and rec['params']['E'] < 0
                  and not any(axis in rec['params'] for axis in 'XYZ')]
        retract = max(values, default=0.0)
    compiler = {'environment': 'REAL_SOURCE_VIRTUAL', 'manual_alignment': True,
                'pause_motion_owner': 'host_scripts', 'pause_scripts_reviewed_for_virtual': True,
                'limits': config['limits'], 'parking_xy': config['parking_xy'],
                'z_lift_mm': config['z_lift_mm'], 'retract_mm': retract,
                'derive_entry_travel': True, 'observer_markers': True,
                'fixture_height_mm': config.get('fixture_height_mm', 4.32),
                'transition_clearance_z': config.get('transition_clearance_z', 10.0),
                'xy_feedrate': config.get('xy_feedrate', 3000),
                'z_feedrate': config.get('z_feedrate', 600),
                'dry_run_z_offset_mm': config.get('dry_run_z_offset_mm', 10)}
    if 'home_xyz' in config:
        compiler['home_xyz'] = config['home_xyz']
    job, report = compile_virtual(paths, compiler, analyzed_segments=segments)
    metadata = ''.join('; OCP SOURCE_NAME %d %s\n' % (i, json.dumps(Path(name).name, ensure_ascii=True))
                       for i, name in enumerate(names, 1)).encode('ascii')
    metadata += b'; OCP MANUAL ALIGNMENT - ORIGINAL SEGMENT COORDINATES\n'
    total_line = ('; OCP TOTAL_LAYERS %d\n' % report['layers']).encode('ascii')
    job = job.replace(total_line, total_line + metadata, 1)
    report['sha256'] = hashlib.sha256(job).hexdigest()
    if report.get('linear_advance_diagnostic'):
        report['unresolved'].append(report['linear_advance_diagnostic'])
    report['unresolved'].append('Manual alignment, fixture placement and full toolhead clearance require review; Z clearance only covers reviewed fixtures.')
    if config.get('anti_oozing', True):
        report['unresolved'].append('Anti-oozing requires the reviewed standby pause and resume scripts; no scripts are installed automatically. Restore temperature before any resume-script extrusion.')
    if not config.get('pause_scripts_reviewed'):
        report['unresolved'].append('Host pause and resume scripts require review.')
    if not config.get('limits_verified'):
        report['unresolved'].append('Printer travel limits are provisional.')
    report['assembly'] = {'marks': [], 'interpretation': 'Manual alignment; original source coordinates are retained.'}
    geometry = {'kind': 'MANUAL_ALIGNMENT_REFERENCE', 'live_print_approved': False,
                'segments': [{k: v for k, v in g.items() if k != '_paths'} for g in geometries]}
    result = {'job': job, 'report': report, 'geometry': geometry, 'svg': b''}
    if dry_run:
        result['dry_run'], result['dry_run_report'] = compile_dry_run(job, compiler)
    return result
