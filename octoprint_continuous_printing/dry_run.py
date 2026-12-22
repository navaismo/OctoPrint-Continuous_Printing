"""Create a non-extruding, unheated inspection run from a unified candidate."""
import argparse
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path

from .__main__ import write_atomic
from .core.modal_state import State, apply
from .core.models import MachineProfile
from .core.parser import ValidationError, parse
from .virtual_compiler import number


def compile_dry_run(candidate, config):
    """Offset modeled Z and preserve XY without issuing any E or heater commands."""
    offset = config.get('dry_run_z_offset_mm')
    if type(offset) not in (int, float) or not math.isfinite(offset) or offset <= 0:
        raise ValidationError('dry-run Z offset must be positive and finite')
    limit = config['limits']
    if len(limit) != 3 or any(len(axis) != 2 or axis[0] >= axis[1] for axis in limit):
        raise ValidationError('invalid axis limits')
    profile = MachineProfile('dry-run-virtual', tuple(x[0] for x in limit), tuple(x[1] for x in limit),
                             300, 120, arc_p_circles=False, workspace_planes=False,
                             verified_commands=('M73', 'M73_L', 'M413', 'M420', 'M84'), mesh_verified=True,
                             home_xyz=tuple(config['home_xyz']) if config.get('home_xyz') is not None else None)
    text = candidate.decode('utf-8') if isinstance(candidate, bytes) else candidate
    if not text.startswith(('; VIRTUAL PRINTER ONLY', '; OctoPrint Continuous Printing v')):
        raise ValidationError('expected a Continuous Printing unified job')
    state = State()
    out = ['; DRY RUN - NO EXTRUSION OR HEATING',
           '; Requires separate non-extruding pause and resume scripts.',
           '; OCP dry-run Z offset %s mm' % number(offset)]
    checkpoints, suppressed, home_seen, checkpoint_id, source_mode_known = [], {}, False, None, False

    def emit(command, region='body'):
        line = parse(command)[0]
        if line.command == 'G17':
            pass
        elif line.command in ('G2', 'G3') and 'P' in line.params:
            apply(state, replace(line, params={k:v for k,v in line.params.items() if k != 'P'}), profile, region)
        else:
            apply(state, line, profile, region)
        out.append(command)

    for source_line, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            out.append(raw)
            continue
        if raw.startswith(('@OCP_SEGMENT ', '@OCP_LAYER ')):
            out.append(raw)
            continue
        if raw.strip().lower() == '@pause':
            if not checkpoint_id:
                raise ValidationError('pause is missing its manufacturing checkpoint metadata')
            checkpoints.append({'id': checkpoint_id,
                                'source_line': source_line, 'source_pause_xyz': list(state.xyz),
                                'source_pause_feed': state.feed})
            checkpoint_id = None
            out.append('@pause')
            continue
        if raw.startswith('; OCP CHECKPOINT '):
            checkpoint_id = raw[len('; OCP CHECKPOINT '):].split(' ', 1)[0]
        line = parse(raw)[0]
        cmd, params = line.command, dict(line.params)
        if cmd in ('G90', 'G91'):
            source_mode_known = True
        if cmd is None:
            if raw.lower().startswith('; max_z_height:'):
                try: object_z = float(raw.split(':', 1)[1].strip())
                except ValueError as exc: raise ValidationError('invalid maximum Z metadata') from exc
                out.append('; max_z_height: %s' % number(object_z + offset))
            else:
                out.append(raw)
            continue
        if cmd == 'M73' and 'R' in params:
            params.pop('R')
            if not params:
                out.append('; OCP DRY-RUN OMITTED ' + raw)
                continue
            emit(cmd + ''.join(' %s%s' % (key, number(value)) for key, value in params.items()))
            continue
        if cmd in ('M104', 'M109', 'M140', 'M190', 'M82', 'M83', 'M221', 'M900') or cmd == 'G92':
            suppressed[cmd] = suppressed.get(cmd, 0) + 1
            out.append('; OCP DRY-RUN OMITTED ' + raw)
            continue
        if cmd == 'G28':
            if home_seen:
                raise ValidationError('ambiguous repeated homing')
            previous_absolute = state.xyz_absolute
            emit(raw, 'startup')
            z_feed = config.get('z_feedrate', 600)
            if type(z_feed) not in (int, float) or not math.isfinite(z_feed) or z_feed <= 0:
                raise ValidationError('invalid Z feedrate')
            emit('G91', 'startup'); emit('G1 Z%s F%s' % (number(offset), number(z_feed)), 'startup')
            if previous_absolute is not False:
                emit('G90', 'startup')
            home_seen = True
            continue
        if cmd in ('G0', 'G1', 'G2', 'G3'):
            if not home_seen or not source_mode_known or state.xyz_absolute is None:
                raise ValidationError('motion before homing or with unknown positioning mode')
            had_e = 'E' in params
            params.pop('E', None)
            if 'Z' in params and state.xyz_absolute:
                params['Z'] += offset
            if had_e:
                suppressed['motion_E'] = suppressed.get('motion_E', 0) + 1
            if not params:
                out.append('; OCP DRY-RUN OMITTED ' + raw)
                continue
            command = cmd + ''.join(' %s%s' % (key, number(value)) for key,value in params.items())
            if line.comment:
                command += ' ; ' + line.comment
            emit(command)
            continue
        if cmd == 'M84':
            params.pop('E', None)
            emit('M84' + ''.join(' ' + key for key in params), 'shutdown')
            continue
        if cmd in ('M201', 'M203', 'M205', 'M204'):
            params.pop('R' if cmd == 'M204' else 'E', None)
            if not params:
                out.append('; OCP DRY-RUN OMITTED ' + raw)
                continue
            emit(cmd + ''.join(' %s%s' % (key, number(value)) for key, value in params.items()))
            continue
        emit(raw, 'shutdown' if cmd == 'M84' else 'body')
    segments = sum(raw.startswith('; OCP SEGMENT ') for raw in text.splitlines())
    if segments < 2 or len(checkpoints) != 2 * segments - 1:
        raise ValidationError('manufacturing pause count does not match the segment count')
    result = ('\n'.join(out) + '\n').encode('utf-8')
    return result, {'environment': 'REAL_SOURCE_VIRTUAL', 'kind': 'MOTION_ONLY_DRY_RUN',
                    'live_print_approved': False, 'sha256': hashlib.sha256(result).hexdigest(),
                    'input_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
                    'z_offset_mm': offset, 'checkpoints': checkpoints, 'suppressed': suppressed,
                    'pause_motion_owner': 'dry_run_host_scripts',
                    'unresolved': ['homing may contact bed or probe', 'physical axis clearance and obstacles',
                                   'dry-run scripts and cancellation must be verified before physical use']}


def disabled_dry_run_scripts(config):
    """Prepare disabled drafts without an extruder or heater command."""
    limit = config['limits']; park = config['parking_xy']; lift = config['z_lift_mm']
    zmin,zmax=limit[2]
    for value in (lift,zmin,zmax,*park): number(value)
    if lift <= 0 or zmax-zmin < lift: raise ValidationError('invalid dry-run lift')
    guard = ('pause_position.x is not none and pause_position.y is not none and '
             'pause_position.z is not none and pause_position.f is not none and '
             '%s <= pause_position.x <= %s and %s <= pause_position.y <= %s and '
             '%s <= pause_position.z <= %s' % (number(limit[0][0]),number(limit[0][1]),
               number(limit[1][0]),number(limit[1][1]),number(zmin),number(zmax-lift)))
    begin='; DISABLED DRY-RUN DRAFT - DO NOT INSTALL OR EXECUTE\n{% if false %}\n{% if '+guard+' %}\n'
    end='{% else %}\nM117 Pause data or clearance invalid\n@cancel\n{% endif %}\n{% endif %}\n'
    pause=(begin+'M400\nG91\nG1 Z%s F600\nG90\nG1 X%s Y%s F3000\nM400\n' % (number(lift),number(park[0]),number(park[1]))+end)
    resume=(begin+'G90\nG1 X{{ pause_position.x }} Y{{ pause_position.y }} F3000\n'
            'G1 Z{{ pause_position.z }} F600\nG1 F{{ pause_position.f }}\nM400\n'+end)
    return pause,resume


def main():
    p=argparse.ArgumentParser(description='Create an offline, unheated motion-only dry-run candidate.')
    p.add_argument('--config',required=True,type=Path);p.add_argument('--output-dir',required=True,type=Path)
    p.add_argument('candidate',type=Path); args=p.parse_args()
    try:
        targets=[args.output_dir/'DRY-RUN-NOT-APPROVED.gcode',args.output_dir/'dry-run-report.json']
        protected={args.candidate.resolve(),args.config.resolve()}
        if any(t.is_symlink() or t.resolve() in protected for t in targets):raise ValidationError('output conflicts with input')
        data,report=compile_dry_run(args.candidate.read_bytes(),json.loads(args.config.read_text()))
        args.output_dir.mkdir(parents=True,exist_ok=True)
        write_atomic(targets[0],data);write_atomic(targets[1],(json.dumps(report,indent=2,sort_keys=True)+'\n').encode())
    except (OSError,ValueError,TypeError,KeyError,ValidationError) as exc:p.exit(1,'Dry-run compilation failed: %s\n'%exc)
    print('Dry-run candidate written; physical use is not approved.')


if __name__=='__main__':main()
