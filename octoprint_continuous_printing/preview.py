"""Build a deliberately inert, source-preserving unified workflow preview."""
import argparse
import hashlib
import json
from pathlib import Path

from .__main__ import write_atomic
from .core.conditional import analyze_segment
from .core.parser import ValidationError


def build_preview(paths, profile=None):
    """Describe the proposed job without emitting any executable printer commands."""
    if not 2 <= len(paths) <= 16:
        raise ValidationError('between two and sixteen sources are required')
    segments = [analyze_segment('s%d' % (i + 1), path, profile) for i, path in enumerate(paths)]
    lines = ['; NON-EXECUTABLE PREVIEW: DO NOT PRINT',
             '; Every source and planned command is commented out.',
             '; Alignment, parking, pause scripts, restoration and physical clearance require review.']
    checkpoints = []

    def source_range(segment, start, end, role):
        lines.append('; OCP BEGIN %s %s' % (segment['id'], role))
        for rec in segment['records'][start - 1:end]:
            lines.append('; SOURCE %s:%d %s' % (segment['id'], rec['line'], rec['raw']))
        lines.append('; OCP END %s %s' % (segment['id'], role))

    def checkpoint(segment, kind, action):
        name = '%s_%s' % (kind, segment['id'])
        lines.extend(['; OCP CHECKPOINT %s: %s' % (name, action), '; PLANNED @pause'])
        checkpoints.append({'id': name, 'kind': kind, 'segment': segment['id'],
                            'expected_operator_action': action, 'preview_line': len(lines)})

    first = segments[0]
    b = first['source_boundaries']
    source_range(first, 1, b['proposed_startup_end'], 'header_and_startup')
    lines.extend(['; OCP ALIGNMENT MARKS: UNRESOLVED',
                  '; PLACEHOLDER MARK A: coordinates and geometry unresolved.',
                  '; PLACEHOLDER MARK B: coordinates and geometry unresolved.',
                  '; PLACEHOLDER: object, fabric, fixture and magnet clearance require review.'])
    for i, segment in enumerate(segments):
        b = segment['source_boundaries']
        source_range(segment, b['proposed_startup_end'] + 1, b['insertion_after_line'], 'first_layer')
        action = ('Insert fabric and magnets, then continue.' if i == 0 else
                  'Return fabric to alignment marks and position magnets, then continue.')
        checkpoint(segment, 'insert', action)
        source_range(segment, b['insertion_after_line'] + 1, b['proposed_body_end'], 'remaining_body')
        if i + 1 < len(segments):
            lines.extend(['; OCP TRANSITION: UNRESOLVED',
                          '; PLANNED M400',
                          '; PLACEHOLDER: reviewed retract, bounded Z clearance and bed presentation.',
                          '; PLACEHOLDER: restoration and safe entry to the next first layer.'])
            checkpoint(segment, 'reposition', 'Move fabric and printed material clear of the next base area, then continue.')
    last = segments[-1]
    b = last['source_boundaries']
    source_range(last, b['proposed_body_end'] + 1, b['executable_end'], 'finalization')
    data = ('\n'.join(lines) + '\n').encode('utf-8')
    report = {'kind': 'NON_EXECUTABLE_UNIFIED_PREVIEW', 'executable': False,
              'live_print_approved': False, 'preview_sha256': hashlib.sha256(data).hexdigest(),
              'segments': [{'id': s['id'], 'source': s['source'], 'boundaries': s['source_boundaries'],
                            'state_contract': s['state_contract'], 'firmware_requirements': s['firmware_requirements']}
                           for s in segments],
              'checkpoints': checkpoints,
              'alignment': {'fabric_orientation': None, 'fabric_width_mm': None,
                            'marks': [{'id': 'A', 'coordinates': None, 'geometry': None},
                                      {'id': 'B', 'coordinates': None, 'geometry': None}]},
              'transitions': [{'from_segment': segments[i]['id'], 'to_segment': segments[i + 1]['id'],
                               'entry_anchor': None, 'exit_anchor': None, 'seam_clearance_mm': None,
                               'relative_displacement_mm': None, 'parking': None,
                               'bed_presentation': None, 'z_clearance_mm': None,
                               'obstacle_envelope': None} for i in range(len(segments) - 1)],
              'configuration_placeholders': ['fabric_orientation', 'fabric_width', 'mark_coordinates',
                  'mark_geometry', 'entry_and_exit_anchors', 'seam_clearance', 'relative_displacement',
                  'parking_and_bed_presentation', 'bounded_z_clearance', 'obstacle_envelopes',
                  'retract_and_state_restoration', 'native_pause_script_compatibility'],
              'blockers': ['source boundaries require review', 'alignment marks are not generated',
                  'transition and obstacle geometry are unresolved', 'segment state continuity is not established',
                  'native pause scripts and physical behavior are unverified'],
              'note': 'Source commands are comments; this preview is not a printable job.'}
    return data, report


def main():
    parser = argparse.ArgumentParser(description='Generate an inert unified workflow preview, never a printable job.')
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--machine-profile', type=Path)
    parser.add_argument('sources', nargs='+', type=Path)
    args = parser.parse_args()
    try:
        outputs = [args.output_dir / 'UNIFIED-PREVIEW-NOT-PRINTABLE.gcode.txt', args.output_dir / 'preview-report.json']
        protected = {p.resolve() for p in args.sources}
        if args.machine_profile:
            protected.add(args.machine_profile.resolve())
        if any(p.resolve() in protected or p.is_symlink() for p in outputs):
            raise ValidationError('output would overwrite an input or symbolic link')
        profile = json.loads(args.machine_profile.read_text(encoding='utf-8')) if args.machine_profile else None
        preview, report = build_preview(args.sources, profile)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        write_atomic(outputs[0], preview)
        write_atomic(outputs[1], (json.dumps(report, indent=2, sort_keys=True) + '\n').encode())
    except (ValidationError, OSError, ValueError, TypeError) as exc:
        parser.exit(1, 'Preview failed: %s\n' % exc)
    print('Inert preview written; NOT APPROVED FOR PRINTING.')


if __name__ == '__main__':
    main()
