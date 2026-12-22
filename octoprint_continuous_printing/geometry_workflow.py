"""Derive provisional alignment references from source geometry and seam anchors."""
import math
import re
from .core.conditional import analyze_segment
from .core.parser import ValidationError
from .layout import extract


def _setting(segment, key):
    pattern = re.compile(r'^;\s*' + re.escape(key) + r'\s*=\s*([^\s,;]+)')
    values = [m.group(1) for rec in segment['records'] if (m := pattern.match(rec['raw']))]
    if len(values) != 1:
        raise ValidationError('missing or ambiguous slicer setting: ' + key)
    try:
        value = float(values[0])
    except ValueError as exc:
        raise ValidationError('invalid slicer setting: ' + key) from exc
    if not math.isfinite(value) or value <= 0:
        raise ValidationError('invalid slicer setting: ' + key)
    return value


def plan(paths, config):
    axis = config.get('transport_axis')
    if axis not in ('X', 'Y'):
        raise ValidationError('select X or Y fabric transport')
    if len(paths) < 2:
        raise ValidationError('select at least two source files')
    transitions = config.get('transitions')
    if not isinstance(transitions, list) or len(transitions) != len(paths)-1:
        raise ValidationError('each segment transition needs seam anchors')
    def numeric(key, positive=False):
        v = config.get(key)
        if type(v) not in (int, float) or not math.isfinite(v) or (positive and v <= 0):
            raise ValidationError('invalid ' + key)
        return v
    width = numeric('fabric_width_mm', True)
    center = numeric('fabric_center_mm')
    plate_x = numeric('plate_width_mm', True)
    plate_y = numeric('plate_depth_mm', True)
    margin = numeric('mark_margin_mm', True)
    length = numeric('mark_length_mm', True)
    segments = [analyze_segment('s%d' % (i+1), p) for i,p in enumerate(paths)]
    geometries = [extract(s) for s in segments]
    if any(g['unresolved_moves'] or not g['bounds_centerline_mm'] for g in geometries):
        raise ValidationError('source geometry is incomplete; alignment marks cannot be placed')
    values = {}
    for key in ('filament_diameter', 'initial_layer_line_width', 'initial_layer_print_height', 'filament_flow_ratio', 'retraction_length'):
        found = [_setting(s, key) for s in segments]
        if max(found) - min(found) > 1e-7:
            raise ValidationError('incompatible slicer setting: ' + key)
        values[key] = found[0]
    along = 0 if axis == 'X' else 1
    across = 1 - along
    direction = config.get('gap_direction', -1)
    if direction not in (-1, 1):
        raise ValidationError('select a seam gap direction')
    displacements = []
    for transition in transitions:
        transition_direction = transition.get('gap_direction', direction)
        if transition_direction not in (-1, 1):
            raise ValidationError('invalid transition seam direction')
        a, b, gap = transition.get('exit_xy'), transition.get('entry_xy'), transition.get('gap_mm')
        if (not isinstance(a, list) or len(a) != 2 or not isinstance(b, list) or len(b) != 2 or
            any(type(v) not in (int,float) or not math.isfinite(v) for v in a+b) or
            type(gap) not in (int,float) or not math.isfinite(gap) or gap < 0):
            raise ValidationError('each transition needs finite XY anchors and nonnegative clearance')
        d = [b[i]-a[i] for i in range(2)]
        d[along] += transition_direction * gap
        if 'displacement_xy_mm' in transition:
            d = transition['displacement_xy_mm']
            if not isinstance(d, list) or len(d) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in d):
                raise ValidationError('fabric displacement must be finite XY coordinates')
        displacements.append(d)
    bounds = [g['bounds_centerline_mm'] for g in geometries]
    lo = min(center-width/2, *(b[across][0] for b in bounds))
    hi = max(center+width/2, *(b[across][1] for b in bounds))
    positions = [lo-margin-length, hi+margin]
    multiplier = config.get('mark_flow_multiplier', 1.0)
    if type(multiplier) not in (int, float) or not math.isfinite(multiplier) or multiplier <= 0:
        raise ValidationError('invalid alignment mark flow multiplier')
    extrusion = length*values['initial_layer_line_width']*values['initial_layer_print_height']/(math.pi*(values['filament_diameter']/2)**2)*values['filament_flow_ratio']*multiplier
    marks = []
    for x in positions:
        for transition, displacement in zip(transitions, displacements):
            initial = transition['exit_xy'][along]
            final = initial + displacement[along]
            for at, role in ((final, 'final_seam'), (final+2, 'final_seam_pair'), (initial, 'initial_alignment')):
                start = [0., 0.]; end = [0., 0.]
                cross = x - displacement[across] if role == 'initial_alignment' else x
                start[across], end[across] = cross, cross+length
                start[along] = end[along] = at
                if any(v < 0 or v > limit for point in (start,end) for v,limit in zip(point,(plate_x,plate_y))):
                    raise ValidationError('alignment marks do not fit the configured build plate')
                existing = next((m for m in marks if start == m['start'] and end == m['end']), None)
                if existing:
                    if existing['role'] != role:
                        raise ValidationError('different alignment references overlap; adjust the transition anchors')
                    continue
                marks.append({'start': start, 'end': end, 'extrusion_mm': extrusion, 'role': role})
    # Fabric and deposited centerline rectangles are exclusions; dimensions and
    # toolhead clearance still require physical review.
    fabric = ([0, center-width/2, plate_x, center+width/2] if axis == 'X' else
              [center-width/2, 0, center+width/2, plate_y])
    exclusions = [fabric] + [[b[0][0], b[1][0], b[0][1], b[1][1]] for b in bounds]
    return {'segments': segments, 'geometry': geometries, 'marks': marks, 'exclusions': exclusions,
            'displacements': displacements, 'settings': values, 'plate': [plate_x, plate_y], 'fabric': fabric}


def assembly_svg(p):
    width, depth = p['plate']
    shifts = [[sum(d[i] for d in p['displacements'][j:]) for i in range(2)]
              for j in range(len(p['geometry']))]
    xmin, xmax, ymin, ymax = 0, width, 0, depth
    for geometry, (dx, dy) in zip(p['geometry'], shifts):
        bounds = geometry['bounds_centerline_mm']
        xmin, xmax = min(xmin, bounds[0][0]+dx), max(xmax, bounds[0][1]+dx)
        ymin, ymax = min(ymin, depth-bounds[1][1]-dy), max(ymax, depth-bounds[1][0]-dy)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s %s %s %s">' %
           (xmin-10, ymin-10, xmax-xmin+20, ymax-ymin+20),
           '<rect width="%s" height="%s" fill="white" stroke="black"/>' % (width, depth),
           '<g transform="translate(0 %s) scale(1 -1)">' % depth]
    f = p['fabric']
    svg.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#3298dc" fill-opacity=".12"/>' % (f[0], f[1], f[2]-f[0], f[3]-f[1]))
    colors = ['#0077bb', '#cc3311', '#009988', '#aa4499']
    for i, geometry in enumerate(p['geometry']):
        dx,dy = shifts[i]
        layer, feature, outer_lines = 0, None, set()
        for record in p['segments'][i]['records']:
            raw = record['raw'].strip()
            if raw == ';LAYER_CHANGE':
                layer += 1
            elif raw.startswith(';TYPE:'):
                feature = raw[6:].strip().lower()
            if layer >= 1 and feature in ('outer wall', 'external perimeter'):
                outer_lines.add(record['line'])
        contour = [(a,b,n) for a,b,n in geometry['_paths'] if n in outer_lines]
        if not contour:
            contour = geometry['_paths']
        seen = set()
        contour = [(a,b,n) for a,b,n in contour
                   if (key := (round(a[0], 4), round(a[1], 4), round(b[0], 4), round(b[1], 4))) not in seen
                   and not seen.add(key)]
        commands = ['M %.3f %.3f L %.3f %.3f' % (a[0]+dx, a[1]+dy, b[0]+dx, b[1]+dy)
                    for a,b,_ in contour]
        svg.append('<path d="%s" fill="none" stroke="%s" stroke-width=".35"/>' % (' '.join(commands), colors[i%len(colors)]))
    for mark in p['marks']:
        a,b=mark['start'],mark['end']
        svg.append('<path d="M %.3f %.3f L %.3f %.3f" stroke="#b000b0" stroke-width="1"/>' % (a[0],a[1],b[0],b[1]))
    svg.append('</g></svg>')
    return ('\n'.join(svg)+'\n').encode()
