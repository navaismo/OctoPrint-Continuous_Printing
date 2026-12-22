"""Deterministic, offline-only compilation with source provenance."""
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
from .slicers import OrcaSlicerAdapter, ReviewedRangesAdapter
from .modal_state import State, apply
from .parser import ValidationError, parse
from .validator import Diagnostic, DiagnosticsError, preflight
from .transitions import symbolic_transition

MAX_SOURCE_BYTES = 16 * 1024 * 1024
WARNING = '; OCP COMPILE ONLY - NOT APPROVED FOR LIVE PRINTING'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_profile(profile):
    if profile.firmware_id not in ('marlin', 'ender3v3se-unverified'):
        raise ValidationError('unknown firmware profile')
    if profile.arc_p_circles not in (None, True, False) or profile.workspace_planes not in (None, True, False):
        raise ValidationError('invalid firmware capabilities')
    values = list(profile.min_xyz) + list(profile.max_xyz) + [profile.max_hotend, profile.max_bed]
    if (not profile.id or len(profile.min_xyz) != 3 or len(profile.max_xyz) != 3 or
            not all(isinstance(x, (float, int)) and math.isfinite(x) for x in values) or
            any(a >= b for a, b in zip(profile.min_xyz, profile.max_xyz)) or
            profile.max_hotend <= 0 or profile.max_bed <= 0):
        raise ValidationError('invalid machine profile')


def signature(s):
    return (s.xyz, s.xyz_absolute, s.relative_e, s.feed, round(s.retract, 9),
            s.hotend, s.bed, s.fan, s.acceleration, s.homed, s.plane, s.motion_limits, s.speed_percent,
            s.flow_percent, s.leveling, s.power_loss)


def _compile_job(profile, segments):
    validate_profile(profile)
    if not 2 <= len(segments) <= 16:
        raise ValidationError('between two and sixteen segments are required')
    sources = []
    for i, seg in enumerate(segments):
        if i < len(segments) - 1:
            if seg.advance_after_mm is None:
                if not isinstance(seg.transition, dict) or seg.transition.get('physically_verified') is not False:
                    raise ValidationError('unresolved advance requires an explicitly unverified symbolic transition')
            elif not math.isfinite(seg.advance_after_mm) or seg.advance_after_mm <= 0:
                raise ValidationError('each specified advance must be positive')
        elif seg.advance_after_mm is not None:
            raise ValidationError('final segment must not have an advance')
        path = Path(seg.path)
        with path.open('rb') as f:
            raw = f.read(MAX_SOURCE_BYTES + 1)
        if len(raw) > MAX_SOURCE_BYTES:
            raise ValidationError('source exceeds size limit')
        try:
            lines = parse(raw.decode('utf-8'))
        except UnicodeDecodeError as exc:
            raise ValidationError('source must be UTF-8') from exc
        if any(l.comment.upper().startswith(('OCP CHECKPOINT', 'OCP SEGMENT', 'OCP COMPILE')) for l in lines):
            raise ValidationError('source contains reserved OCP marker')
        if not 0 < seg.startup_end < seg.body_end < len(lines):
            raise ValidationError('invalid or empty source regions')
        startup, body, shutdown = lines[:seg.startup_end], lines[seg.startup_end:seg.body_end], lines[seg.body_end:]
        state = State()
        for line in startup:
            apply(state, line, profile, 'startup')
        if not state.homed or state.xyz_absolute is None or state.relative_e is None:
            raise ValidationError('startup must home and establish positioning modes')
        entry = state.copy()
        movements = []
        for line in body:
            before = state.copy()
            apply(state, line, profile, 'body')
            delta = state.e_delta - before.e_delta
            xy_motion = state.xyz[:2] != before.xyz[:2] or line.command in ('G2', 'G3')
            movements.append(state.xyz[2] if delta > before.retract + 1e-9 and xy_motion else None)
        adapters = {'reviewed_ranges': ReviewedRangesAdapter, 'orca': OrcaSlicerAdapter}
        if seg.adapter not in adapters:
            raise ValidationError('unknown slicer adapter')
        try:
            metadata = adapters[seg.adapter]().analyze(lines, seg, movements)
        except ValidationError as exc:
            raise DiagnosticsError([Diagnostic('error', 'LAYER_OR_CHECKPOINT', path.name,
                                               body[0].number, 's%d' % (i + 1), str(exc),
                                               'Review layer markers, heights and insertion boundary.')]) from exc
        split = metadata.insertion_index
        exit_state = state.copy()
        for line in shutdown:
            apply(state, line, profile, 'shutdown')
        sources.append((seg, raw, startup, body, shutdown, split, entry, exit_state, metadata))
    # Identical startup is a conservative requirement: retained settings and priming
    # must not be silently discarded from independently sliced segments.
    if any([l.raw for l in x[2]] != [l.raw for l in sources[0][2]] for x in sources[1:]):
        raise ValidationError('startup regions differ')
    output = [WARNING]
    source_map = []
    omitted = []
    checkpoints = []
    state = State()

    def emit(lines, index, region, expected=None):
        for line in lines:
            before_e = state.e_delta
            apply(state, line, profile, region)
            if expected is not None:
                source_before = expected.e_delta
                apply(expected, line, profile, region)
                if abs((state.e_delta - before_e) - (expected.e_delta - source_before)) > 1e-8:
                    raise DiagnosticsError([Diagnostic('error', 'EXTRUSION_MISMATCH', Path(sources[index][0].path).name, line.number, 's%d' % (index + 1), 'extrusion delta differs from source', 'Reset or reconcile extrusion coordinates before this move.')])
            output.append(line.raw)
            source_map.append({'output_line': len(output), 'segment': index + 1, 'source_line': line.number})

    emit(sources[0][2], 0, 'startup')
    for i, (seg, raw, startup, body, shutdown, split, entry, exit_state, metadata) in enumerate(sources):
        if signature(state) != signature(entry):
            raise DiagnosticsError([Diagnostic('error', 'BOUNDARY_STATE', Path(seg.path).name, body[0].number, 's%d' % (i + 1), 'boundary machine state differs from independent startup', 'Adjust the source plan to establish compatible states.')])
        output.append('; OCP SEGMENT %d' % (i + 1))
        expected = entry.copy()
        emit(body[:split], i, 'body', expected)
        checkpoint = 'insert_%d' % (i + 1)
        output.append('; OCP CHECKPOINT ' + checkpoint)
        checkpoints.append({'id': checkpoint, 'after_output_line': len(output), 'segment': i + 1, 'type': 'insertion'})
        emit(body[split:], i, 'body', expected)
        if signature(state) != signature(exit_state):
            raise ValidationError('segment %d: body state differs from independent source' % (i + 1))
        if i < len(sources) - 1:
            checkpoint = 'reposition_%d' % (i + 1)
            output.append('; OCP CHECKPOINT ' + checkpoint)
            checkpoints.append({'id': checkpoint, 'after_output_line': len(output), 'segment': i + 1, 'type': 'reposition', 'advance_mm': seg.advance_after_mm})
        if i:
            omitted.extend({'segment': i + 1, 'source_line': l.number, 'reason': 'duplicate startup'} for l in startup)
        if i < len(sources) - 1:
            omitted.extend({'segment': i + 1, 'source_line': l.number, 'reason': 'intermediate shutdown'} for l in shutdown)
    emit(sources[-1][4], len(sources) - 1, 'shutdown', sources[-1][7].copy())
    artifact = ('\n'.join(output) + '\n').encode('utf-8')
    manifest = {'schema_version': 2, 'compiler_version': '0.0.1', 'live_print_approved': False,
                'mode': 'compile_only', 'validation_status': 'pass_compile_only', 'firmware_profile': profile.firmware_id, 'profile': asdict(profile),
                'profile_sha256': digest(json.dumps(asdict(profile), sort_keys=True, separators=(',', ':')).encode()),
                'segments': [{'id': 's%d' % (i + 1), 'source': Path(s[0].path).name,
                              'sha256': digest(s[1]), 'startup_end': s[0].startup_end,
                              'body_end': s[0].body_end, 'insertion_after_layer': s[0].insertion_after_layer,
                              'advance_after_mm': s[0].advance_after_mm, 'adapter': s[0].adapter,
                              'layer_count': s[8].layer_count, 'thumbnails': list(s[8].thumbnails),
                              'slicer_version': s[8].slicer_version, 'transition': s[0].transition,
                              'symbolic_transition': symbolic_transition(s[0].transition) if s[0].transition is not None else None} for i, s in enumerate(sources)],
                'compiled': {'sha256': digest(artifact)}, 'checkpoints': checkpoints,
                'source_map': source_map, 'omitted_lines': omitted}
    report = {'schema_version': 1, 'live_print_approved': False, 'result': 'pass_compile_only',
              'findings': [{'severity': 'warning', 'code': 'LIVE_PRINT_PROHIBITED',
                            'source': None, 'line': None, 'segment': None, 'suggestion': None,
                            'message': 'No runtime gating, parking, collision or physical safety validation is implemented.'}],
              'source_count': len(sources), 'checkpoints': checkpoints,
              'transition_planning_complete': False, 'live_execution_eligible': False}
    from .manifest import validate_manifest
    validate_manifest(manifest, artifact, {'s%d' % (i + 1): s[0].path for i, s in enumerate(sources)})
    return artifact, manifest, report


def compile_job(profile, segments):
    """Return artifacts or structured blocking diagnostics; never stream to a printer."""
    try:
        validate_profile(profile)
        if not 2 <= len(segments) <= 16:
            raise ValidationError('between two and sixteen segments are required')
        findings = preflight(profile, segments, MAX_SOURCE_BYTES)
        if findings:
            raise DiagnosticsError(findings)
        return _compile_job(profile, segments)
    except DiagnosticsError:
        raise
    except (ValidationError, OSError, ValueError, TypeError) as exc:
        raise DiagnosticsError([Diagnostic('error', 'COMPILE_BLOCKED', None, None, None,
                                           str(exc), 'Review the plan, source regions and machine state.')]) from exc
