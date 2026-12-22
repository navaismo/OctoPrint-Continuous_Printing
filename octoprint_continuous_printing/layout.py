"""Extract conditional deposition centerlines and propose a review-only layout."""
import argparse
import json
import math
from pathlib import Path

from .__main__ import write_atomic
from .core.conditional import analyze_segment, initial_state, observe, field
from .core.parser import ValidationError, Line


def extract(segment):
    state = initial_state()
    state['units'] = field('mm', status='ASSUMED')
    state['xyz_mode'] = field('absolute', status='ASSUMED')
    state['e_mode'] = field('relative', status='ASSUMED')
    paths, unresolved = [], []
    for rec in segment['records']:
        if rec['phase'] not in ('initialization', 'body') or not rec['command']:
            continue
        line = Line(rec['line'], rec['raw'], rec['command'], rec['params'], '')
        before = [state[k]['value'] for k in ('x', 'y', 'z')]
        emode, old_e = state['e_mode']['value'], state['e_coordinate']['value']
        observe(state, line, set())
        after = [state[k]['value'] for k in ('x', 'y', 'z')]
        if rec['phase'] != 'body' or line.command not in ('G0', 'G1', 'G2', 'G3') or 'E' not in line.params:
            continue
        if emode == 'relative':
            delta = line.params['E']
        elif emode == 'absolute' and old_e is not None:
            delta = line.params['E'] - old_e
        else:
            unresolved.append({'line': line.number, 'reason': 'unknown extrusion delta'})
            continue
        if delta <= 0:
            continue
        if line.command in ('G2', 'G3'):
            unresolved.append({'line': line.number, 'reason': 'extruding arc bounds not calculated'})
            continue
        if before[:2] == after[:2]:
            continue
        if any(v is None or not math.isfinite(v) for v in before + after):
            unresolved.append({'line': line.number, 'reason': 'unknown deposition coordinates'})
            continue
        # Positive E is a conservative candidate: pressure or unretraction can reduce deposition.
        paths.append((before, after, line.number))
    if paths:
        points = [p for a, b, _ in paths for p in (a, b)]
        bounds = [[min(p[i] for p in points), max(p[i] for p in points)] for i in range(3)]
        anchors = {'first_candidate_xyz': paths[0][0], 'last_candidate_xyz': paths[-1][1]}
    else:
        bounds, anchors = None, None
    return {'segment': segment['id'], 'source_sha256': segment['source']['sha256'],
            'bounds_centerline_mm': bounds, 'candidate_anchors': anchors,
            'candidate_deposit_moves': len(paths), 'unresolved_moves': unresolved,
            'assumptions': ['millimeters', 'initial absolute XYZ and relative E as provided',
                            'positive-E XY motion is a conservative deposition candidate',
                            'paths are nozzle centerlines without extrusion width or physical deformation'],
            '_paths': paths}


def propose(paths, width=220, depth=220, marker_length=5, display_margin=5, exclusions=(), anchors=None):
    if len(paths) < 2:
        raise ValidationError('at least two sources are required')
    analyses = [extract(analyze_segment('s%d' % (i+1), p)) for i, p in enumerate(paths)]
    boxes = []
    for a in analyses:
        if a['bounds_centerline_mm']:
            b = a['bounds_centerline_mm']
            boxes.append([b[0][0], b[1][0], b[0][1], b[1][1]])
    boxes.extend(exclusions)
    for box in boxes:
        if (not isinstance(box, (list, tuple)) or len(box) != 4 or
                any(type(v) not in (int, float) or not math.isfinite(v) for v in box) or
                box[0] > box[2] or box[1] > box[3]):
            raise ValidationError('invalid exclusion rectangle')
    candidates = []
    for x, y in ((10, 10), (width-15, 10), (10, depth-10), (width-15, depth-10),
                 (10, depth/2), (width-15, depth/2)):
        if any(a['unresolved_moves'] or a['bounds_centerline_mm'] is None for a in analyses):
            break
        linebox = [x-display_margin, y-display_margin, x+marker_length+display_margin, y+display_margin]
        if x < 0 or x+marker_length > width or y < 0 or y > depth:
            continue
        if all(linebox[2] < b[0] or linebox[0] > b[2] or linebox[3] < b[1] or linebox[1] > b[3] for b in boxes):
            candidates.append({'start': [x, y], 'end': [x+marker_length, y], 'status': 'PROPOSED_UNREVIEWED'})
    result = {'kind': 'CONDITIONAL_LAYOUT', 'live_print_approved': False,
              'plate_mm': [width, depth], 'segments': [], 'candidate_marks': candidates,
              'unresolved': ['fabric width and footprint', 'fabric orientation', 'magnet dimensions and positions',
                             'fixture dimensions and positions', 'seam anchors and displacement',
                             'nozzle width and deposited material envelope', 'physical transition clearance'],
              'note': 'Candidate marks avoid modeled bounding boxes with a visualization margin only; fabric and obstacles are unknown.'}
    if anchors is not None:
        if not isinstance(anchors, dict):
            raise ValidationError('anchors must be an object')
        exit_xy, entry_xy = anchors.get('exit_xy'), anchors.get('entry_xy')
        if any(not isinstance(p, list) or len(p) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in p)
               for p in (exit_xy, entry_xy)):
            raise ValidationError('both anchors must be finite XY coordinates')
        result['anchor_alignment'] = {'exit_xy': exit_xy, 'entry_xy': entry_xy,
                                      'relative_xy_to_coincide': [exit_xy[i] - entry_xy[i] for i in range(2)],
                                      'physical_transport_mm': None, 'seam_clearance_mm': None,
                                      'status': 'PROPOSED_UNREVIEWED'}
    colors = ['#0077bb', '#cc3311', '#009988', '#aa4499']
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="-5 -15 %s %s">' % (width+10, depth+30),
           '<rect x="0" y="0" width="%s" height="%s" fill="#fafafa" stroke="#222"/>' % (width, depth),
           '<g transform="translate(0 %s) scale(1 -1)">' % depth]
    for i, analysis in enumerate(analyses):
        coords = []
        for a,b,_ in analysis['_paths']:
            coords.append('M %.3f %.3f L %.3f %.3f' % (a[0],a[1],b[0],b[1]))
        svg.append('<path d="%s" fill="none" stroke="%s" stroke-width="0.32"/>' % (' '.join(coords), colors[i % len(colors)]))
        clean = dict(analysis); del clean['_paths']; result['segments'].append(clean)
    for mark in candidates:
        a,b=mark['start'],mark['end']
        svg.append('<path d="M %s %s L %s %s" stroke="#b000b0" stroke-width="1"/>' % (a[0],a[1],b[0],b[1]))
    legend = ' / '.join('%s: %s' % (a['segment'], colors[i % len(colors)]) for i, a in enumerate(analyses))
    svg.extend(['</g>', '<text x="0" y="-4" font-size="3.5">Conditional centerlines; marks in purple; physical clearance unresolved</text>',
                '<text x="0" y="%s" font-size="3.5">%s; axes in mm</text>' % (depth+8, legend), '</svg>'])
    return result, ('\n'.join(svg)+'\n').encode()


def main():
    p = argparse.ArgumentParser(description='Create a conditional alignment layout; not a physical clearance check.')
    p.add_argument('--output-dir', required=True, type=Path)
    p.add_argument('--layout-config', type=Path, help='Optional reviewed exclusions and selected anchors as JSON.')
    p.add_argument('sources', nargs='+', type=Path)
    a = p.parse_args()
    try:
        outputs = [a.output_dir / 'layout.json', a.output_dir / 'layout.svg']
        protected = {s.resolve() for s in a.sources}
        if a.layout_config:
            protected.add(a.layout_config.resolve())
        if any(x.is_symlink() or x.resolve() in protected for x in outputs):
            raise ValidationError('output would overwrite an input or symlink')
        config = json.loads(a.layout_config.read_text()) if a.layout_config else {}
        report, svg = propose(a.sources, exclusions=config.get('exclusions', ()), anchors=config.get('anchors'))
        a.output_dir.mkdir(parents=True, exist_ok=True)
        write_atomic(outputs[0], (json.dumps(report, indent=2, sort_keys=True)+'\n').encode())
        write_atomic(outputs[1], svg)
    except (ValidationError, OSError, ValueError, TypeError) as exc:
        p.exit(1, 'Layout failed: %s\n' % exc)
    print('Conditional layout written; physical clearance remains unresolved.')


if __name__ == '__main__':
    main()
