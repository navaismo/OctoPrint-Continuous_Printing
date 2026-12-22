"""Compile Orca jobs as inspection candidates for the bundled virtual printer."""
from dataclasses import replace
import argparse
import hashlib
import json
import math
import re
from pathlib import Path

from . import __version__
from .core.conditional import analyze_segment
from .core.modal_state import State, apply
from .core.models import MachineProfile
from .core.parser import ValidationError, parse
from .runtime.restoration import plan_restoration


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValidationError('expected a finite numeric configuration value')
    return format(value, '.10g')


def disabled_pause_scripts(config):
    """Render review drafts; host cancellation behavior is not asserted here."""
    limits, park = config['limits'], config['parking_xy']
    z_min, z_max = limits[2]
    lift = config['z_lift_mm']
    compensation = config.get('pause_compensation_mm', 0.8)
    for v in (z_min, z_max, lift, compensation, *park):
        number(v)
    if lift <= 0 or compensation <= 0 or z_max-z_min < lift or len(park) != 2:
        raise ValidationError('invalid pause-script configuration')
    guard = ('pause_position.x is not none and pause_position.y is not none and '
             'pause_position.z is not none and pause_position.e is not none and '
             'pause_position.f is not none and %s <= pause_position.x <= %s and '
             '%s <= pause_position.y <= %s and %s <= pause_position.z <= %s' %
             (number(limits[0][0]), number(limits[0][1]), number(limits[1][0]), number(limits[1][1]),
              number(z_min), number(z_max-lift)))
    standby = config.get('anti_oozing', False)
    standby_target = config.get('standby_temperature', 175)
    if standby:
        number(standby_target)
        if not 0 < standby_target <= 300:
            raise ValidationError('invalid nozzle standby temperature')
        guard += (' and pause_position.t is not none and '
                  'pause_temperature.get(pause_position.t, {}).get("target") is not none and '
                  'pause_temperature.get(pause_position.t, {}).get("target") > 0')
    purge = config.get('purge_enabled', False)
    purge_length = config.get('purge_length_mm', 1.0)
    if purge:
        number(purge_length)
        if not standby or not config.get('purge_zone_reviewed') or purge_length <= 0:
            raise ValidationError('purging requires standby restoration, a positive amount and a reviewed parking purge zone')
    prefix = ('; DISABLED REVIEW DRAFT - DO NOT INSTALL OR EXECUTE\n'
              '; Cancellation fallback is unverified and is not a physical safety guarantee.\n'
              '{% if false %}\n{% if ' + guard + ' %}\n')
    suffix = ('{% else %}\nM117 Pause data or clearance invalid\n@cancel\n'
              '{% endif %}\n{% endif %}\n')
    pause = (prefix + 'M400\nG91\nM83\nG1 E-%s F2400\n' % number(compensation) +
             'G1 Z{{ [%s, %s - pause_position.z] | min }} F600\n' % (number(lift), number(z_max)) +
             'G90\nM83\nG1 X%s Y%s F3000\nM400\n' % (number(park[0]),number(park[1])) +
             ('M104 S%s\n' % number(standby_target) if standby else '') + suffix)
    resume = (prefix + ('M109 S{{ pause_temperature.get(pause_position.t).get("target") }}\n' if standby else '') +
              'G90\nM83\n' + ('G1 E%s F2400 ; reviewed purge at parked position\n' % number(purge_length) if purge else '') +
              'G1 X{{ pause_position.x }} Y{{ pause_position.y }} F3000\n'
              'G1 Z{{ pause_position.z }} F600\nG1 E%s F2400\n' % number(compensation) +
              'G92 E{{ pause_position.e }}\nM83\nG1 F{{ pause_position.f }}\nM400\n' + suffix)
    return pause, resume


def review_shutdown(segments, moves, config):
    """Report conservative XY overlaps, never physical collision clearance."""
    if len(segments) != 2 or not all(k in config for k in ('seam_anchors', 'seam_gap_centerline_mm',
                                                              'fabric_center_x_mm', 'fabric_width_provisional_mm')):
        return {'status': 'UNRESOLVED', 'reason': 'assembly configuration not supplied'}
    from .layout import extract
    bounds = [extract(s)['bounds_centerline_mm'] for s in segments]
    if any(b is None for b in bounds):
        return {'status': 'UNRESOLVED', 'reason': 'source geometry unavailable'}
    anchors = config['seam_anchors']
    dy = anchors['part2'][1] - config['seam_gap_centerline_mm'] - anchors['part1'][1]
    footprints = [
        ('assembled_part1', [bounds[0][0][0], bounds[0][1][0]+dy,
                             bounds[0][0][1], bounds[0][1][1]+dy], bounds[0][2][1]),
        ('part2', [bounds[1][0][0], bounds[1][1][0], bounds[1][0][1], bounds[1][1][1]], bounds[1][2][1]),
    ]
    center, width = config['fabric_center_x_mm'], config['fabric_width_provisional_mm']
    details = []
    for move in moves:
        start, end = move['start_xyz'], move['end_xyz']
        if any(v is None for v in start + end):
            details.append({**move, 'status': 'UNKNOWN_POSITION'})
            continue
        box = [min(start[0],end[0]), min(start[1],end[1]), max(start[0],end[0]), max(start[1],end[1])]
        overlaps = []
        for name, rect, z_top in footprints:
            if not (box[2] < rect[0] or box[0] > rect[2] or box[3] < rect[1] or box[1] > rect[3]):
                overlaps.append({'footprint': name, 'nominal_nozzle_z_above_object_mm': min(start[2],end[2])-z_top})
        details.append({**move, 'conservative_xy_bbox_overlaps': overlaps,
                        'crosses_provisional_fabric_x_band': box[2] >= center-width/2 and box[0] <= center+width/2})
    return {'status': 'PHYSICAL_CLEARANCE_UNRESOLVED', 'motions': details,
            'method': 'Conservative XY bounding boxes and nozzle-center heights only; not collision validation.',
            'unresolved': ['toolhead and probe offsets', 'magnets and fixtures', 'fabric deformation and support',
                           'machine travel and actual printing tolerances']}



def source_display_metadata(segment):
    """Extract slicer estimates for display without changing source trajectories."""
    heights, estimates = [], []
    height_pattern = re.compile(r'^;\s*layer_height\s*=\s*([0-9]+(?:\.[0-9]*)?|\.[0-9]+)\s*$', re.I)
    time_pattern = re.compile(r'^;\s*estimated printing time \(normal mode\)\s*=\s*(.*?)\s*$', re.I)
    for rec in segment['records']:
        raw = rec['raw']
        if not raw.startswith(';'):
            continue
        if match := height_pattern.match(raw):
            value = float(match.group(1))
            if 0 < value <= 65.535:
                heights.append(value)
        if match := time_pattern.match(raw):
            text = match.group(1).strip()
            tokens = re.findall(r'(\d+)\s*([dhms])', text, re.I)
            if tokens and not re.sub(r'(\d+)\s*([dhms])', '', text, flags=re.I).strip():
                seconds = sum(int(v) * {'d': 86400, 'h': 3600, 'm': 60, 's': 1}[unit.lower()] for v, unit in tokens)
                if seconds > 0:
                    estimates.append(seconds)
    return {'layer_height_mm': heights[0] if len(heights) == 1 else None,
            'estimated_seconds': estimates[0] if len(estimates) == 1 else None}

def compile_virtual(paths, config, *, analyzed_segments=None):
    """Return virtual-only executable G-code and a report; never approve physical use."""
    environment = config.get('environment')
    if environment not in ('VIRTUAL_ONLY', 'REAL_SOURCE_VIRTUAL'):
        raise ValidationError('only explicitly virtual jobs are supported')
    real = environment == 'REAL_SOURCE_VIRTUAL'
    manual = config.get('manual_alignment') is True
    if real and not manual and config.get('marks') is None:
        from .assembly_layout import propose_marks
        config = dict(config, marks=propose_marks(paths, config))
    owner = config.get('pause_motion_owner')
    if owner == 'compiler':
        if config.get('pause_scripts_empty') is not True:
            raise ValidationError('compiler parking requires explicitly empty pause scripts')
    elif owner == 'host_scripts':
        if config.get('pause_scripts_reviewed_for_virtual') is not True:
            raise ValidationError('host-owned parking requires reviewed virtual scripts')
    else:
        raise ValidationError('choose exactly one owner for pause motions')
    if len(paths) < 2:
        raise ValidationError('at least two segments are required')
    limit = config.get('limits')
    if not isinstance(limit, list) or len(limit) != 3 or any(not isinstance(x, list) or len(x) != 2 for x in limit):
        raise ValidationError('three explicit axis bounds are required')
    for a, b in limit:
        number(a); number(b)
        if a >= b:
            raise ValidationError('invalid axis bounds')
    profile = MachineProfile('virtual', tuple(x[0] for x in limit), tuple(x[1] for x in limit),
                             300, 120, arc_p_circles=not real, workspace_planes=not real,
                             verified_commands=('M73', 'M73_L', 'M413', 'M420', 'M84'),
                             mesh_verified=True, home_xyz=tuple(config['home_xyz']) if config.get('home_xyz') is not None else None)
    park = config.get('parking_xy')
    if not isinstance(park, list) or len(park) != 2:
        raise ValidationError('parking_xy must be supplied')
    for i, value in enumerate(park):
        number(value)
        if not limit[i][0] <= value <= limit[i][1]:
            raise ValidationError('parking outside virtual bounds')
    lift = config.get('z_lift_mm')
    clearance = config.get('transition_clearance_z', 10.0) if manual else None
    if manual:
        number(clearance)
        fixture = config.get('fixture_height_mm', 4.32)
        number(fixture)
        if fixture < 0 or clearance < fixture or not limit[2][0] <= clearance <= limit[2][1]:
            raise ValidationError('invalid fixture height or transition clearance')
    number(lift)
    if lift <= 0:
        raise ValidationError('z_lift_mm must be positive')
    xy_feed, z_feed = config.get('xy_feedrate', 3000), config.get('z_feedrate', 600)
    number(xy_feed); number(z_feed)
    if xy_feed <= 0 or z_feed <= 0:
        raise ValidationError('travel feedrates must be positive')
    xy_feed, z_feed = number(xy_feed), number(z_feed)
    retract = config.get('retract_mm')
    number(retract)
    if retract < 0:
        raise ValidationError('retract_mm cannot be negative')
    if manual:
        marks = []
    else:
        marks = config.get('marks')
        excluded = config.get('excluded_rectangles')
        if not isinstance(marks, list) or not marks or not isinstance(excluded, list):
            raise ValidationError('mark paths and excluded rectangles are required')
        rects = []
        for rect in excluded:
            if not isinstance(rect, list) or len(rect) != 4:
                raise ValidationError('invalid excluded rectangle')
            for v in rect: number(v)
            if rect[0] > rect[2] or rect[1] > rect[3]:
                raise ValidationError('invalid excluded rectangle')
            rects.append(rect)
        for mark in marks:
            if not isinstance(mark, dict) or not isinstance(mark.get('start'), list) or not isinstance(mark.get('end'), list):
                raise ValidationError('each mark needs a start and end')
            a, b = mark['start'], mark['end']
            if len(a) != 2 or len(b) != 2 or a == b:
                raise ValidationError('mark must be a nonzero XY line')
            for pt in (a, b):
                for i, v in enumerate(pt):
                    number(v)
                    if not limit[i][0] <= v <= limit[i][1]:
                        raise ValidationError('mark outside virtual bounds')
            # Bounding-box rejection is conservative for a straight line.
            lo = [min(a[i], b[i]) for i in range(2)]
            hi = [max(a[i], b[i]) for i in range(2)]
            if any(not (hi[0] < r[0] or lo[0] > r[2] or hi[1] < r[1] or lo[1] > r[3]) for r in rects):
                raise ValidationError('mark intersects an excluded footprint')
            number(mark.get('extrusion_mm'))
            if mark['extrusion_mm'] <= 0:
                raise ValidationError('mark extrusion must be positive')
        mark_z = config.get('mark_z_mm'); number(mark_z)
        if not limit[2][0] <= mark_z <= limit[2][1]:
            raise ValidationError('mark height outside bounds')
    segments = (analyzed_segments if analyzed_segments is not None else
                [analyze_segment('s%d' % (i+1), path) for i, path in enumerate(paths)])
    if len(segments) != len(paths):
        raise ValidationError('segment analysis count does not match sources')
    if real:
        for segment in segments:
            if any(c['classification'] != 'NON_DEPOSITING_HELICAL_Z_HOP_TRAVEL' for c in segment['helix_contexts']):
                raise ValidationError('unverified arc context in real-source candidate')
    display = [source_display_metadata(segment) for segment in segments]
    have_estimates = all(item['estimated_seconds'] is not None for item in display)
    has_source_progress = [any(rec['phase'] == 'body' and rec['command'] == 'M73' and 'P' in rec['params']
                               for rec in segment['records']) for segment in segments]
    progress_weights = ([item['estimated_seconds'] for item in display] if have_estimates else
                        [len(segment['source_boundaries']['layer_lines']) for segment in segments])
    total_weight = sum(progress_weights)
    has_layer_eta = [any(rec['phase'] == 'body' and rec['command'] == 'M73' and 'R' in rec['params']
                         for rec in segment['records']) for segment in segments]
    remaining_after = [sum(item['estimated_seconds'] for item in display[i+1:]) if have_estimates else None
                       for i in range(len(display))]
    total_layers = sum(len(s['source_boundaries']['layer_lines']) for s in segments)
    max_object_z = max(max(s['source_boundaries']['layer_z']) for s in segments)
    state = State()
    out = [('; OctoPrint Continuous Printing v' + __version__) if manual else
           '; VIRTUAL PRINTER ONLY - NOT APPROVED FOR PHYSICAL PRINTING',
           '; OCP pause motion owner: ' + owner,
           '; OCP TOTAL_LAYERS %d' % total_layers,
           '; max_z_height: %.2f' % max_object_z]
    if display[0]['layer_height_mm'] is not None:
        out.append('; layer_height = ' + number(display[0]['layer_height_mm']))
    for index, item in enumerate(display, 1):
        if item['layer_height_mm'] is not None:
            out.append('; OCP SEGMENT_LAYER_HEIGHT %d %s' % (index, number(item['layer_height_mm'])))
    checkpoints, changes, layer, local_layer, shutdown_moves = [], [], 0, 0, []
    segment_index = 0
    pending_retract = False
    last_progress = -1

    def emit(command, region='body'):
        line = parse(command)[0]
        if real and line.command == 'G17':
            pass  # Fixed XY firmware ignores G17; the original command stays in the artifact.
        elif real and line.command in ('G2', 'G3') and 'P' in line.params:
            modeled = replace(line, params={k: v for k, v in line.params.items() if k != 'P'})
            apply(state, modeled, profile, region)
        else:
            apply(state, line, profile, region)
        out.append(command)

    def emit_progress(fraction, region='body'):
        nonlocal last_progress
        completed = sum(progress_weights[:segment_index]) + progress_weights[segment_index] * fraction
        percentage = min(99, max(0, int(100 * completed / total_weight)))
        if percentage > last_progress:
            emit('M73 P%d' % percentage, region)
            last_progress = percentage

    def source_records(s, start, end, region):
        nonlocal layer, local_layer, pending_retract
        for rec in s['records'][start - 1:end]:
            raw, cmd = rec['raw'], rec['command']
            if raw.strip() == ';LAYER_CHANGE':
                layer += 1
                local_layer += 1
                out.extend([raw, '; OCP GLOBAL_LAYER %d/%d' % (layer, total_layers),
                            '; OCP LOCAL_LAYER %d' % local_layer])
                if not has_source_progress[segment_index] or last_progress < 0:
                    emit_progress((local_layer - 1) / len(s['source_boundaries']['layer_lines']), region)
                if have_estimates and not has_layer_eta[segment_index]:
                    layers = len(s['source_boundaries']['layer_lines'])
                    seconds = display[segment_index]['estimated_seconds'] * (layers - local_layer + 1) / layers + remaining_after[segment_index]
                    emit('M73 R%d' % min(71582788, math.ceil(seconds / 60)), region)
                if config.get('observer_markers'):
                    out.append('@OCP_LAYER %d %d' % (local_layer, layer))
            elif raw.startswith('; total layer number:'):
                if config.get('observer_markers'):
                    out.extend(['; total layer number: %d' % total_layers, '; OCP SOURCE ' + raw])
                else:
                    out.extend(['; OCP SOURCE ' + raw, '; total layer number: %d' % total_layers])
            elif raw.lower().startswith('; max_z_height:'):
                out.append('; OCP SOURCE ' + raw)
            elif cmd == 'M73':
                out.append('; OCP ORIGINAL_PROGRESS ' + raw)
                if 'P' in rec['params']:
                    emit_progress(rec['params']['P'] / 100, region)
                if have_estimates and 'R' in rec['params']:
                    minutes = min(71582788, int(rec['params']['R']) + math.ceil(remaining_after[segment_index] / 60))
                    emit('M73 R%d' % minutes, region)
            elif cmd == 'M117' and re.match(r'^\s*M117\s+DASHBOARD_LAYER_INDICATOR\s+\d+\s*(?:;.*)?$', raw, re.I):
                out.append('; OCP ORIGINAL_LAYER_INDICATOR ' + raw)
            elif pending_retract and cmd in ('G0', 'G1') and 'E' in rec['params']:
                p = rec['params']
                if (state.relative_e is not True or set(p) - {'E', 'F'} or p['E'] >= 0 or
                        abs(state.retract + p['E']) > 1e-7 or state.e_position is None):
                    raise ValidationError('segment entry retraction cannot be safely reconciled')
                out.append('; OCP NORMALIZED EXISTING RETRACTION ' + raw)
                if 'F' in p:
                    emit('G1 F' + number(p['F']))
                emit('G92 E' + number(state.e_position + p['E']))
                changes.append({'segment': s['id'], 'source_line': rec['line'],
                                'original': raw, 'reason': 'matching retraction already present'})
                pending_retract = False
            elif pending_retract and cmd in ('G0', 'G1', 'G2', 'G3') and any(k in rec['params'] for k in 'XYZ'):
                raise ValidationError('segment moves before entry retraction is reconciled')
            elif cmd:
                before = state.xyz
                emit(raw, region)
                if region == 'shutdown' and cmd in ('G0', 'G1') and any(k in rec['params'] for k in 'XY'):
                    shutdown_moves.append({'source_line': rec['line'], 'command': raw,
                                           'start_xyz': list(before), 'end_xyz': list(state.xyz)})
            else:
                out.append(raw)

    def restore(required):
        plan = plan_restoration(state, required, profile, 'virtual', 'SIMULATION',
              {'checkpoint_confirmed': True, 'prior_barrier_completed': True,
               'position_confident': True, 'thermal_fault_absent': True})
        if not plan.ready:
            raise ValidationError('restoration blocked: ' + ', '.join(plan.blockers))
        for command in plan.commands:
            emit(command)

    def at_pause(name, action, resume_xyz=None):
        if manual:
            message = ('Remove assembly, replace PEI' if name.startswith('reposition_') else
                       'Insert and tension fabric' if name == 'insert_1' else
                       'Align assembly, tension fabric')
            emit('M117 ' + message)
        saved = state.copy()
        if any(v is None for v in saved.xyz) or saved.feed is None or saved.xyz_absolute is None or saved.relative_e is None:
            raise ValidationError('pause state is incomplete')
        target = saved.xyz if resume_xyz is None else resume_xyz
        if any(v is None for v in target):
            raise ValidationError('resume coordinates are unknown')
        safe_z = max(saved.xyz[2], target[2]) + lift
        travel_z = max(saved.xyz[2], target[2], clearance) if manual else safe_z
        if safe_z > limit[2][1] or travel_z > limit[2][1]:
            raise ValidationError('configured lift exceeds Z bound')
        if owner == 'host_scripts':
            if saved.xyz_absolute is not True or saved.relative_e is not True or saved.e_position is None:
                raise ValidationError('virtual host scripts require known absolute XYZ and relative E')
            emit('M400')
            # Establish a known logical E immediately before OctoPrint captures position.
            emit('G92 E0')
            out.extend(['; OCP CHECKPOINT %s %s' % (name, action), '@pause'])
            # The reviewed virtual scripts return to this exact modal and logical state.
            # A move to the next segment is separate from pause parking.
            emit('G92 E' + number(saved.e_position))
            if tuple(target) != saved.xyz:
                emit('G91'); emit('M83')
                added = max(0.0, retract - state.retract)
                if added: emit('G1 E-%s F2400' % number(added))
                emit('G90'); emit('M83')
                emit('G1 Z%s F%s' % (number(travel_z), z_feed))
                emit('G1 X%s Y%s F%s' % (number(target[0]), number(target[1]), xy_feed))
                emit('G1 Z%s F%s' % (number(target[2]), z_feed))
                if added: emit('G1 E%s F2400' % number(added))
                restore(replace(saved, xyz=tuple(target), e_position=state.e_position))
            checkpoints.append({'id': name, 'action': action, 'safe_z': safe_z,
                                'pause_motion_owner': 'host_scripts',
                                'source_pause_xyz': saved.xyz, 'source_pause_e': 0.0,
                                'original_e_coordinate': saved.e_position,
                                'source_pause_feed': saved.feed,
                                'post_resume_entry_xyz': list(target),
                                'transition_travel_z': travel_z if tuple(target) != saved.xyz else None,
                                'entry_clearance_physically_verified': False})
            return
        emit('M400')
        emit('G91'); emit('M83')
        added = max(0.0, retract - state.retract)
        if added: emit('G1 E-%s F2400' % number(added))
        emit('G90'); emit('M83')
        emit('G1 Z%s F%s' % (number(safe_z), z_feed))
        emit('G1 X%s Y%s F%s' % (number(park[0]), number(park[1]), xy_feed))
        emit('M400')
        out.extend(['; OCP CHECKPOINT %s %s' % (name, action), '@pause'])
        emit('G1 X%s Y%s F%s' % (number(target[0]), number(target[1]), xy_feed))
        emit('G1 Z%s F%s' % (number(target[2]), z_feed))
        if added: emit('G1 E%s F2400' % number(added))
        required = replace(saved, xyz=tuple(target))
        restore(required)
        checkpoints.append({'id': name, 'action': action, 'safe_z': safe_z,
                            'added_retraction_mm': added})

    if have_estimates:
        emit('M73 P0 R%d' % min(71582788, math.ceil(sum(item['estimated_seconds'] for item in display) / 60)), 'startup')
        last_progress = 0
    first = segments[0]; b = first['source_boundaries']
    if real:
        out.append('; OCP startup assumption: millimeters, absolute XYZ and absolute E for the original wipe')
        emit('G21', 'startup'); emit('G90', 'startup'); emit('M82', 'startup')
    source_records(first, 1, b['proposed_startup_end'], 'startup')
    entry = state.copy()
    if any(x is None for x in entry.xyz) or entry.feed is None or entry.e_position is None:
        raise ValidationError('startup state is incomplete')
    if not manual:
        out.append('; OCP ALIGNMENT MARKS - VIRTUAL CONFIGURATION')
        emit('G90'); emit('M83')
        mark_clearance = config.get('mark_travel_clearance_mm', 2.0)
        number(mark_clearance)
        if mark_clearance <= 0:
            raise ValidationError('mark travel clearance must be positive')
        mark_travel_z = max(entry.xyz[2], mark_z) + mark_clearance
        if mark_travel_z > limit[2][1]:
            raise ValidationError('mark travel height exceeds Z bound')
        travel_retract = max(retract, entry.retract)

        def retract_to(target):
            extra = target - state.retract
            if extra > 1e-8:
                emit('G1 E-%s F2400' % number(extra))

        def prime_to(target):
            amount = state.retract - target
            if amount > 1e-8:
                emit('G1 E%s F2400' % number(amount))

        for mark in marks:
            retract_to(travel_retract)
            emit('G1 Z%s F%s' % (number(mark_travel_z), z_feed))
            emit('G1 X%s Y%s F%s' % (number(mark['start'][0]), number(mark['start'][1]), xy_feed))
            emit('G1 Z%s F%s' % (number(mark_z), z_feed))
            prime_to(0)
            emit('G1 X%s Y%s E%s F600' % (number(mark['end'][0]), number(mark['end'][1]), number(mark['extrusion_mm'])))
        retract_to(travel_retract)
        emit('G1 Z%s F%s' % (number(mark_travel_z), z_feed))
        emit('G1 X%s Y%s F%s' % (number(entry.xyz[0]), number(entry.xyz[1]), xy_feed))
        emit('G1 Z%s F%s' % (number(entry.xyz[2]), z_feed))
        prime_to(entry.retract)
        emit('G92 E' + number(entry.e_position))
        # Added marker material changes the cumulative E total, not the source entry coordinate or retract.
        desired = replace(entry, e_delta=state.e_delta, e_position=state.e_position)
        restore(desired)
        marker_end_state = {'xyz': list(state.xyz), 'e_position': state.e_position,
                            'retract_mm': state.retract, 'feed': state.feed,
                            'xyz_absolute': state.xyz_absolute, 'relative_e': state.relative_e}

    for i, seg in enumerate(segments):
        segment_index = i
        if i:
            emit_progress(0)
        if i and have_estimates:
            emit('M73 R%d' % min(71582788, math.ceil((display[i]['estimated_seconds'] + remaining_after[i]) / 60)))
        b = seg['source_boundaries']
        local_layer = 0
        out.append('; OCP SEGMENT %d' % (i + 1))
        if config.get('observer_markers'):
            out.append('@OCP_SEGMENT %d' % (i + 1))
        if i:
            independent = State()
            if real:
                for command in ('G21', 'G90', 'M82'):
                    apply(independent, parse(command)[0], profile, 'startup')
            for rec in seg['records'][:b['proposed_startup_end']]:
                if rec['command']:
                    apply(independent, parse(rec['raw'])[0], profile, 'startup')
            desired = replace(independent, xyz=state.xyz, e_position=state.e_position,
                              e_delta=state.e_delta, retract=state.retract,
                              linear_advance_k=(independent.linear_advance_k if independent.linear_advance_k is not None
                                                else state.linear_advance_k))
            if manual and desired.bed != state.bed:
                raise ValidationError('segments have different bed temperature targets')
            prior_hotend = state.hotend
            restore(desired)
            if real and desired.hotend is not None and desired.hotend != prior_hotend:
                emit('M109 S' + number(desired.hotend))
            for thumb in b['thumbnails']:
                out.append('; OCP SEGMENT_THUMBNAIL %d' % (i + 1))
                out.extend(r['raw'] for r in seg['records'][thumb['start_line']-1:thumb['end_line']])
        source_records(seg, b['proposed_startup_end']+1, b['insertion_after_line'], 'body')
        if pending_retract:
            raise ValidationError('segment entry retraction remains unresolved')
        action = (('Insert and tension fabric; install fixtures' if i == 0 else
                   'Align the completed assembly with this first layer; tension fabric and install fixtures')
                  if manual else ('Insert fabric and magnets' if i == 0 else
                  'Return fabric to seam alignment and place magnets'))
        at_pause('insert_%d' % (i+1), action)
        source_records(seg, b['insertion_after_line']+1, b['proposed_body_end'], 'body')
        if i+1 < len(segments):
            # This narrow virtual implementation requires explicit next entry coordinates.
            entries = config.get('next_entries_xyz')
            next_entry = (entries[i] if isinstance(entries, list) and len(entries) == len(segments)-1
                          else config.get('next_entry_xyz') if len(segments) == 2 else None)
            if config.get('derive_entry_travel') is True:
                next_segment = segments[i + 1]
                next_body = next_segment['source_boundaries']
                travel = next((r for r in next_segment['records'][next_body['proposed_startup_end']:next_body['proposed_body_end']]
                               if r['command'] in ('G0', 'G1', 'G2', 'G3') and any(k in r['params'] for k in 'XYZ')), None)
                if (state.xyz_absolute is not True or not travel or travel['command'] not in ('G0', 'G1') or
                        not {'X', 'Y'} <= set(travel['params']) or 'Z' in travel['params'] or 'E' in travel['params']):
                    raise ValidationError('next entry travel cannot be safely derived')
                next_entry = [travel['params']['X'], travel['params']['Y'], state.xyz[2]]
            if not isinstance(next_entry, list) or len(next_entry) != 3:
                raise ValidationError('next_entry_xyz is required')
            for n in next_entry: number(n)
            action = ('Remove fixtures and detach the assembly; clear the plate, reinstall PEI and wait for thermal stabilization'
                      if manual else 'Move fabric clear of next base')
            at_pause('reposition_%d' % (i+1), action, tuple(next_entry))
            pending_retract = state.retract > 1e-7
    last = segments[-1]; b = last['source_boundaries']
    original_footer = last['records'][b['proposed_body_end']:b['executable_end']]
    if real:
        out.append('; OCP ORIGINAL FOOTER - REFERENCE ONLY')
        out.extend('; OCP ORIGINAL ' + rec['raw'] for rec in original_footer)
        out.append('; OCP CONTINUOUS FINALIZATION')
        if any(v is None for v in state.xyz) or state.relative_e is None:
            raise ValidationError('final state is unknown')
        final_z = state.xyz[2] + lift
        if final_z > limit[2][1]:
            raise ValidationError('final lift exceeds Z bound')
        initial_retract = state.retract
        emit('M400', 'shutdown')
        emit('G91', 'shutdown'); emit('M83', 'shutdown')
        added = max(0.0, retract - state.retract)
        if added:
            emit('G1 E-%s F2400' % number(added), 'shutdown')
        emit('G90', 'shutdown'); emit('M83', 'shutdown')
        emit('G1 Z%s F%s' % (number(final_z), z_feed), 'shutdown')
        before = state.xyz
        cmd = 'G1 X%s Y%s F%s' % (number(park[0]), number(park[1]), xy_feed)
        emit(cmd, 'shutdown')
        shutdown_moves.append({'source_line': None, 'command': cmd,
                               'start_xyz': list(before), 'end_xyz': list(state.xyz)})
        emit('M400', 'shutdown'); emit('M106 S0', 'shutdown')
        emit('M104 S0', 'shutdown'); emit('M140 S0', 'shutdown')
        emit('M84 X Y E', 'shutdown')
        finalization = {'initial_retract_mm': initial_retract, 'additional_retract_mm': added,
                        'final_retract_mm': state.retract, 'lift_z_mm': final_z,
                        'parking_xy': park, 'physical_clearance_verified': False}
    else:
        source_records(last, b['proposed_body_end']+1, b['executable_end'], 'shutdown')
        finalization = None
    if have_estimates:
        out.append('M73 R0')
    out.append('M73 P100')
    data = ('\n'.join(out)+'\n').encode()
    return data, {'environment': environment, 'live_print_approved': False,
                  'pause_motion_owner': owner,
                  'sha256': hashlib.sha256(data).hexdigest(), 'layers': total_layers, 'max_object_z_mm': max_object_z,
                  'remaining_time': ('SOURCE_ESTIMATE_EXCLUDING_PAUSES' if have_estimates else 'UNAVAILABLE'),
                  'source_display_metadata': display, 'progress_basis': ('source progress weighted by slicer time estimates' if have_estimates else 'source progress weighted by segment layer counts'),
                  'checkpoints': checkpoints,
                  'segments': [{'id': s['id'], 'source': s['source'], 'thumbnails': s['source_boundaries']['thumbnails']} for s in segments],
                  'unresolved': ['real firmware and physical state', 'physical alignment and collision clearance',
                                 'real pause scripts', 'cross-segment physical extrusion semantics'],
                  'firmware_diagnostics': (['G17 ignored with warning on the fixed-XY reference',
                       'P ignored on verified non-depositing spiral Z-hop helices; original commands preserved'] if real else []),
                  'linear_advance_diagnostic': ('M900 K is preserved; verify that the installed firmware supports the requested linear advance behavior.'
                                                if any(r['command'] == 'M900' for segment in segments for r in segment['records']) else None),
                  'startup_assumptions': (['G21, G90 and M82 establish the original startup wipe interpretation; source startup ends in M83'] if real else []),
                  'marker_travel': None if manual else {'clearance_mm': mark_clearance, 'travel_z_mm': mark_travel_z,
                                    'source_entry_e': entry.e_position, 'source_entry_retract_mm': entry.retract,
                                    'end_state': marker_end_state,
                                    'physical_pressure_verified': False},
                  'finalization': finalization, 'shutdown_review': review_shutdown(segments, shutdown_moves, config),
                  'normalizations': changes}


def main():
    from .__main__ import write_atomic
    parser = argparse.ArgumentParser(description='Compile a synthetic virtual-printer job; never use on hardware.')
    parser.add_argument('--config', required=True, type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('sources', nargs='+', type=Path)
    args = parser.parse_args()
    try:
        outputs = [args.output_dir / 'VIRTUAL-ONLY.gcode', args.output_dir / 'report.json']
        protected = {p.resolve() for p in args.sources} | {args.config.resolve()}
        if any(p.is_symlink() or p.resolve() in protected for p in outputs):
            raise ValidationError('output would overwrite an input or symbolic link')
        config = json.loads(args.config.read_text(encoding='utf-8'))
        data, report = compile_virtual(args.sources, config)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        write_atomic(outputs[0], data)
        write_atomic(outputs[1], (json.dumps(report, indent=2, sort_keys=True) + '\n').encode())
    except (ValidationError, OSError, ValueError, TypeError) as exc:
        parser.exit(1, 'Virtual compilation failed: %s\n' % exc)
    print('Virtual-only job written; NOT APPROVED FOR PHYSICAL PRINTING.')


if __name__ == '__main__':
    main()
