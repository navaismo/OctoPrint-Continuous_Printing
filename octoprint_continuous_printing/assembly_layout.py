"""Create a three-stage, non-authoritative continuous-fabric layout."""
import argparse
import json
import math
import re
from pathlib import Path
from .__main__ import write_atomic
from .core.conditional import analyze_segment
from .core.parser import ValidationError
from .layout import extract


def propose_marks(paths, config):
    """Propose differentiated marks outside the provisional fabric and body bounds."""
    if len(paths) != 2:
        raise ValidationError('mark proposal requires two segments')
    segments = [analyze_segment('s%d' % (i + 1), p) for i, p in enumerate(paths)]
    geometry = [extract(s) for s in segments]
    if any(g['unresolved_moves'] or not g['bounds_centerline_mm'] for g in geometry):
        raise ValidationError('mark proposal requires known deposition bounds')
    def metadata(key):
        values = []
        for segment in segments:
            matches = [re.match(r'^;\s*' + re.escape(key) + r'\s*=\s*(\S+)', r['raw'])
                       for r in segment['records']]
            matches = [m.group(1) for m in matches if m]
            if len(matches) != 1:
                raise ValidationError('missing or ambiguous slicer setting: ' + key)
            try:
                values.append(float(matches[0]))
            except ValueError as exc:
                raise ValidationError('invalid slicer setting: ' + key) from exc
        if any(not math.isfinite(v) or v <= 0 for v in values) or abs(values[0]-values[1]) > 1e-8:
            raise ValidationError('incompatible slicer setting: ' + key)
        return values[0]
    width = config['fabric_width_provisional_mm']; center = config['fabric_center_x_mm']
    margin = config.get('marker_margin_mm', 10); length = config.get('marker_length_mm', 5)
    if any(type(v) not in (float,int) or not math.isfinite(v) or v <= 0 for v in (width, margin, length)):
        raise ValidationError('invalid marker or fabric dimensions')
    left = min(center-width/2, *(g['bounds_centerline_mm'][0][0] for g in geometry))
    right = max(center+width/2, *(g['bounds_centerline_mm'][0][1] for g in geometry))
    xs = [left-margin-length, right+margin]
    initial_y = config['seam_anchors']['part1'][1]
    final_y = config['seam_anchors']['part2'][1] - config['seam_gap_centerline_mm']
    ys = [(final_y, 'final_seam'), (final_y+2, 'final_seam_pair'), (initial_y, 'initial_alignment')]
    diameter=metadata('filament_diameter'); line=metadata('initial_layer_line_width')
    height=metadata('initial_layer_print_height'); flow=metadata('filament_flow_ratio')
    extrusion=length*line*height/(math.pi*(diameter/2)**2)*flow
    if any(x < 0 or x+length > 220 for x in xs) or any(y < 0 or y > 220 for y,_ in ys):
        raise ValidationError('no plate space for proposed marks; adjust the configuration')
    return [{'start':[x,y], 'end':[x+length,y], 'extrusion_mm':extrusion, 'role':role}
            for x in xs for y,role in ys]


def assembly(paths, config):
    if len(paths) != 2:
        raise ValidationError('this assembly layout requires two segments')
    s = [extract(analyze_segment('s%d' % (i+1), p)) for i,p in enumerate(paths)]
    if any(x['unresolved_moves'] or not x['_paths'] for x in s):
        raise ValidationError('incomplete deposition geometry')
    anchors = config['seam_anchors']; a=anchors['part1']; b=anchors['part2']
    gap=config['seam_gap_centerline_mm']
    if (any(not isinstance(v, list) or len(v) != 2 or any(type(n) not in (int, float) or not math.isfinite(n) for n in v)
            for v in (a, b)) or type(gap) not in (int, float) or not math.isfinite(gap) or gap < 0):
        raise ValidationError('seam anchors and nonnegative gap must be finite')
    dx=b[0]-a[0]; dy=b[1]-gap-a[1]
    if abs(dx) > 1e-9:
        raise ValidationError('Y-only transport requires seam anchors with the same X coordinate')
    width=config['fabric_width_provisional_mm']; center=config['fabric_center_x_mm']
    marks=config['marks']; park=config['parking_xy']
    layer_width=config.get('assumed_seam_line_width_mm')
    estimated_gap = None if layer_width is None else gap-layer_width
    report={'kind':'PROVISIONAL_ASSEMBLY_LAYOUT','live_print_approved':False,
            'fabric_width_mm':width,'fabric_center_x_mm':center,'fabric_width_status':'PROVISIONAL',
            'anchors':anchors,'centerline_gap_mm':gap,'net_assembly_displacement_xy_mm':[dx,dy],
            'temporary_withdrawal_mm':None,
            'assumed_line_width_mm':layer_width,'estimated_edge_gap_mm':estimated_gap,
            'estimated_edge_gap_note':'Centerline gap minus assumed equal line widths; physical seam clearance unverified.',
            'parking_xy':park,'marks':marks,
            'segments':[{k:v for k,v in x.items() if k != '_paths'} for x in s],
            'warnings':['fabric width is provisional','temporary withdrawal direction and distance are not established',
                        'magnets, fixtures and toolhead clearance remain unknown',
                        'assembled material extends beyond the build plate',
                        'deposition paths show centerlines, not solid physical geometry']}
    if estimated_gap is not None and estimated_gap < 0:
        report['warnings'].append('nominal centerline separation implies overlapping extrusion widths')
    svg=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 750 390">',
         '<rect width="750" height="390" fill="white"/>',
         '<text x="10" y="12" font-size="7">PROVISIONAL - no physical clearance approval | Y increases upward | dimensions in mm</text>']
    titles=['1. Part1 printing position','2. Withdrawal schematic; distance unknown','3. Final assembly, Part1 shifted Y %.3f' % dy]
    colors=['#0077bb','#cc3311']
    def path_for(paths, shift_y=0):
        return ' '.join('M %.3f %.3f L %.3f %.3f' % (p[0],p[1]+shift_y,q[0],q[1]+shift_y) for p,q,_ in paths)
    for i in range(3):
        ox=10+i*245
        svg.append('<g transform="translate(%d 0)">' % ox)
        svg.append('<text x="0" y="25" font-size="6">%s</text>' % titles[i])
        svg.append('<g transform="translate(0 255) scale(1 -1)">')
        # The second panel depicts cleared fabric schematically, not a measured withdrawal.
        fabric_height = 90 if i == 1 else 310
        svg.append('<rect x="%s" y="-90" width="%s" height="%s" fill="#ddeeff" opacity="0.5"/>' % (center-width/2,width,fabric_height))
        svg.append('<rect x="0" y="0" width="220" height="220" fill="none" stroke="#222" stroke-width="1"/>')
        if i==0:
            svg.append('<path d="%s" fill="none" stroke="%s" stroke-width=".25"/>' % (path_for(s[0]['_paths']),colors[0]))
            svg.append('<circle cx="%s" cy="%s" r="2" fill="#001d77"/>' % tuple(a))
        elif i==1:
            svg.append('<path d="%s" fill="none" stroke="%s" stroke-width=".25"/>' % (path_for(s[1]['_paths']),colors[1]))
            svg.append('<circle cx="110" cy="-45" r="13" fill="none" stroke="#0077bb" stroke-width="1" stroke-dasharray="3 2"/>')
            svg.append('<path d="M 95 -22 L 110 -31 L 125 -22" fill="none" stroke="#0077bb" stroke-width=".8"/>')
            svg.append('<text transform="translate(5 -70) scale(1 -1)" font-size="5">Part1 withdrawn: symbolic, not to scale</text>')
        else:
            svg.append('<path d="%s" fill="none" stroke="%s" stroke-width=".25"/>' % (path_for(s[0]['_paths'],dy),colors[0]))
            svg.append('<path d="%s" fill="none" stroke="%s" stroke-width=".25"/>' % (path_for(s[1]['_paths']),colors[1]))
            svg.append('<circle cx="%s" cy="%s" r="1.4" fill="#001d77"/>' % (a[0]+dx,a[1]+dy))
            svg.append('<circle cx="%s" cy="%s" r="1.4" fill="#660000"/>' % tuple(b))
        for mark in marks:
            x,y=mark['start']; u,v=mark['end']
            svg.append('<path d="M %s %s L %s %s" fill="none" stroke="#9b009b" stroke-width="1"/>' % (x,y,u,v))
        svg.append('<circle cx="%s" cy="%s" r="2" fill="#168000"/>' % tuple(park))
        svg.append('</g></g>')
    svg.extend(['<text x="10" y="367" font-size="6">Blue: Part1 | Red: Part2 | Purple: proposed marks | Green: candidate park | Fabric width 130 mm provisional</text>',
                '<text x="10" y="378" font-size="6">Centerline gap: %s mm | Estimated edge gap: %s mm | Temporary withdrawal distance unknown</text>' % (gap,estimated_gap),'</svg>'])
    return report, ('\n'.join(svg)+'\n').encode()


def main():
    p=argparse.ArgumentParser(description='Draw provisional two-part assembly views.')
    p.add_argument('--config',required=True,type=Path); p.add_argument('--output-dir',required=True,type=Path)
    p.add_argument('sources',nargs=2,type=Path); args=p.parse_args()
    try:
        targets=[args.output_dir/'layout.json',args.output_dir/'layout.svg']
        protected={x.resolve() for x in args.sources}|{args.config.resolve()}
        if any(x.is_symlink() or x.resolve() in protected for x in targets): raise ValidationError('output conflicts with input')
        result,svg=assembly(args.sources,json.loads(args.config.read_text()))
        args.output_dir.mkdir(parents=True,exist_ok=True)
        write_atomic(targets[0],(json.dumps(result,indent=2,sort_keys=True)+'\n').encode());write_atomic(targets[1],svg)
    except (ValidationError,OSError,ValueError,TypeError,KeyError) as exc:
        p.exit(1,'Layout failed: %s\n'%exc)
    print('Provisional assembly layout written.')


if __name__=='__main__': main()
