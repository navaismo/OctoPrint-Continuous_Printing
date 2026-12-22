"""Parse explicit unified-job metadata and track host marker events."""
import json
import re

_TOTAL = re.compile(r'^; OCP TOTAL_LAYERS (\d+)$')
_SEGMENT = re.compile(r'^; OCP SEGMENT (\d+)$')
_GLOBAL = re.compile(r'^; OCP GLOBAL_LAYER (\d+)/(\d+)$')
_LOCAL = re.compile(r'^; OCP LOCAL_LAYER (\d+)$')
_HEIGHT = re.compile(r'^; OCP SEGMENT_LAYER_HEIGHT (\d+) (\d+(?:\.\d+)?)$')
_NAME = re.compile(r'^; OCP SOURCE_NAME (\d+) (.+)$')
_THUMB = re.compile(r'^;\s*thumbnail(?:_(?:PNG|JPG|JPEG))?\s+begin\b', re.I)
_END = re.compile(r'^;\s*thumbnail(?:_(?:PNG|JPG|JPEG))?\s+end\b', re.I)


def read_metadata(data):
    """Return explicitly marked job metadata, or None for ordinary G-code."""
    text = data.decode('utf-8', errors='replace') if isinstance(data, bytes) else data
    lines = text.splitlines()
    total = next((int(m.group(1)) for s in lines if (m := _TOTAL.fullmatch(s))), None)
    if not total:
        return None
    names, thumbs, heights, segment, current_thumb, marker_count = {}, {}, {}, 1, None, 0
    expected_segment, expected_global, local = 1, 1, 0
    for line in lines:
        m = _NAME.fullmatch(line)
        if m:
            try:
                name = json.loads(m.group(2))
            except ValueError:
                raise ValueError('invalid source name metadata')
            if not isinstance(name, str) or len(name) > 255:
                raise ValueError('invalid source name metadata')
            names[int(m.group(1))] = name
        m = _HEIGHT.fullmatch(line)
        if m:
            index, height = int(m.group(1)), float(m.group(2))
            if index in heights or not 0 < height <= 65.535:
                raise ValueError('invalid segment layer height')
            heights[index] = height
        m = _SEGMENT.fullmatch(line)
        if m:
            segment = int(m.group(1))
            if segment != expected_segment:
                raise ValueError('invalid segment sequence')
            expected_segment += 1
            local = 0
        m = _GLOBAL.fullmatch(line)
        if m:
            if int(m.group(1)) != expected_global or int(m.group(2)) != total:
                raise ValueError('invalid global layer sequence')
            expected_global += 1
        m = _LOCAL.fullmatch(line)
        if m:
            local += 1
            if int(m.group(1)) != local:
                raise ValueError('invalid local layer sequence')
        if line.startswith('@OCP_SEGMENT ') or line.startswith('@OCP_LAYER '):
            marker_count += 1
        if _THUMB.match(line):
            current_thumb = [line]
        elif current_thumb is not None:
            current_thumb.append(line)
            if _END.match(line):
                thumbs.setdefault(segment, []).extend(current_thumb)
                current_thumb = None
    count = expected_segment - 1
    if count < 2 or expected_global - 1 != total:
        raise ValueError('incomplete unified metadata')
    if any(i < 1 or i > count for i in heights):
        raise ValueError('invalid segment layer height index')
    return {'total_layers': total, 'segment_count': count, 'names': names, 'layer_heights': heights,
            'thumbnails': thumbs, 'explicit_host_markers': marker_count > 0,
            'mode': 'dry_run' if text.startswith('; DRY RUN') else 'print'}


class JobObserver:
    def __init__(self, metadata):
        self.metadata = metadata
        self.segment = 0
        self.local_layer = 0
        self.global_layer = 0

    def handle(self, command, parameters):
        values = parameters.split() if parameters else []
        if command.upper() == 'OCP_SEGMENT':
            if len(values) != 1 or not values[0].isdigit():
                raise ValueError('invalid segment marker')
            segment = int(values[0])
            if segment != self.segment + 1 or segment > self.metadata['segment_count']:
                raise ValueError('out-of-order segment marker')
            self.segment, self.local_layer = segment, 0
            return {'type': 'segment', 'segment': segment,
                    'name': self.metadata['names'].get(segment, 'Segment %d' % segment),
                    'layer_height_mm': self.metadata.get('layer_heights', {}).get(segment),
                    'thumbnail_lines': self.metadata['thumbnails'].get(segment, [])}
        if command.upper() == 'OCP_LAYER':
            if len(values) != 2 or not all(v.isdigit() for v in values):
                raise ValueError('invalid layer marker')
            local, global_layer = map(int, values)
            if not self.segment or local != self.local_layer + 1 or global_layer != self.global_layer + 1 or global_layer > self.metadata['total_layers']:
                raise ValueError('out-of-order layer marker')
            self.local_layer, self.global_layer = local, global_layer
            return {'type': 'layer', 'local_layer': local, 'global_layer': global_layer,
                    'total_layers': self.metadata['total_layers']}
        return None
