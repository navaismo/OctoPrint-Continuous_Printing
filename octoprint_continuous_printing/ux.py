"""Source information and contour-based seam suggestions for the web interface."""
import base64
import binascii
import math
import re
import hashlib
import json
import threading
from collections import OrderedDict
from pathlib import Path

from .core.conditional import analyze_segment, MAX_SOURCE_BYTES
from .layout import extract


# Keep only compact preview data in memory, never the full parsed G-code.
_PREVIEW_CACHE_LIMIT = 12 * 1024 * 1024
_preview_cache = OrderedDict()
_preview_cache_size = 0
_preview_cache_lock = threading.Lock()


def inspect_source(path):
    """Return a cached preview only when the current source content matches."""
    global _preview_cache_size
    source = Path(path)
    if source.stat().st_size > MAX_SOURCE_BYTES:
        raise ValueError('source exceeds size limit')
    digest = hashlib.sha256()
    with source.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    key = (str(source.resolve()), digest.hexdigest())
    with _preview_cache_lock:
        cached = _preview_cache.get(key)
        if cached is not None:
            _preview_cache.move_to_end(key)
            return json.loads(cached)
    result = _inspect_uncached(source)
    if result['sha256'] != key[1]:
        raise ValueError('source changed during analysis; retry')
    encoded = json.dumps(result, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    if len(encoded) <= _PREVIEW_CACHE_LIMIT:
        with _preview_cache_lock:
            old = _preview_cache.pop(key, None)
            if old is not None:
                _preview_cache_size -= len(old)
            while _preview_cache and _preview_cache_size + len(encoded) > _PREVIEW_CACHE_LIMIT:
                _, removed = _preview_cache.popitem(last=False)
                _preview_cache_size -= len(removed)
            _preview_cache[key] = encoded
            _preview_cache_size += len(encoded)
    return result


def _inspect_uncached(path):
    segment = analyze_segment('source', path)
    geometry = extract(segment)
    records = segment['records']
    def setting(pattern):
        compiled = re.compile(pattern, re.I)
        for record in records:
            if not record['raw'].startswith(';'):
                continue
            match = compiled.match(record['raw'])
            if match:
                return match.group(1).strip().strip('"')
        return None
    duration = setting(r'^;\s*estimated printing time \(normal mode\)\s*=\s*(.+)')
    seconds = None
    if duration:
        units = re.findall(r'(\d+)\s*([dhms])', duration.lower())
        if units:
            seconds = sum(int(value) * {'d':86400, 'h':3600, 'm':60, 's':1}[unit] for value,unit in units)
    initial_height = setting(r'^;\s*initial_layer_print_height\s*=\s*([^\s;]+)')
    try:
        initial_height = float(initial_height)
        if not math.isfinite(initial_height) or initial_height <= 0:
            initial_height = None
    except (TypeError, ValueError):
        initial_height = None
    bounds = geometry['bounds_centerline_mm']
    # Show unique outer contours across layers, without infill or duplicate walls.
    outer_lines = set()
    feature = None
    layer = 0
    for record in records:
        raw = record['raw'].strip()
        if raw == ';LAYER_CHANGE':
            layer += 1
        elif raw.startswith(';TYPE:'):
            feature = raw[6:].strip().lower()
        if layer >= 1 and feature in ('outer wall', 'external perimeter'):
            outer_lines.add(record['line'])
    contour = [(a, b, n) for a, b, n in geometry['_paths'] if n in outer_lines]
    if not contour:
        contour = geometry['_paths']
    seen = set()
    contour = [(a, b, n) for a, b, n in contour
               if (key := (round(a[0], 4), round(a[1], 4), round(b[0], 4), round(b[1], 4))) not in seen
               and not seen.add(key)]
    object_height = (bounds[2][1] - bounds[2][0] + initial_height
                     if bounds and initial_height is not None else None)
    thumb = None
    thumbnails = segment['source_boundaries']['thumbnails']
    if thumbnails:
        item = thumbnails[0]
        payload = ''.join(r['raw'].lstrip('; ').strip() for r in records[item['start_line']:item['end_line']-1])
        if len(payload) <= 4*1024*1024:
            try:
                raw = base64.b64decode(payload, validate=True)
                mime = ('image/png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else
                        'image/jpeg' if raw.startswith(b'\xff\xd8\xff') else None)
                if mime:
                    thumb = 'data:%s;base64,%s' % (mime, payload)
            except (ValueError, binascii.Error):
                pass
    return {'name': segment['source']['name'], 'sha256': segment['source']['sha256'],
            'material': setting(r'^;\s*filament_type\s*=\s*(.+)'), 'duration_seconds': seconds,
            'duration_text': duration, 'layers': len(segment['source_boundaries']['layer_lines']),
            'bounds': bounds, 'object_height_mm': object_height, 'thumbnail': thumb,
            'unresolved': geometry['unresolved_moves'],
            'paths': [[round(a[0],4), round(a[1],4), round(b[0],4), round(b[1],4)]
                      for a,b,_ in contour]}


def intersections(paths, axis, cross):
    """Find deposited line intersections at a shared transverse coordinate."""
    along = 0 if axis == 'X' else 1
    across = 1-along
    result = []
    for line in paths:
        a,b = line[:2],line[2:]
        low,high = sorted((a[across],b[across]))
        if not low-1e-7 <= cross <= high+1e-7:
            continue
        diff = b[across]-a[across]
        if abs(diff) < 1e-9:
            if abs(cross-a[across]) < 1e-7:
                result.extend((a[along],b[along]))
        else:
            ratio = (cross-a[across])/diff
            result.append(a[along] + ratio*(b[along]-a[along]))
    return result


def suggest_anchors(previous, following, axis):
    """Suggest opposite real contour points sharing a transport line."""
    across = 1 if axis == 'X' else 0
    a,b = previous['bounds'],following['bounds']
    if not a or not b:
        return None
    lo=max(a[across][0],b[across][0]); hi=min(a[across][1],b[across][1])
    if lo > hi:
        return None
    for fraction in (.5,.4,.6,.3,.7,.2,.8,.1,.9,0,1):
        cross = lo+(hi-lo)*fraction
        first = intersections(previous['paths'],axis,cross)
        second = intersections(following['paths'],axis,cross)
        if first and second:
            exit_value, entry_value = max(first), min(second)
            axy=[exit_value,cross] if axis == 'X' else [cross,exit_value]
            bxy=[entry_value,cross] if axis == 'X' else [cross,entry_value]
            return {'exit_xy':[round(v,4) for v in axy], 'entry_xy':[round(v,4) for v in bxy],
                    'status':'SUGGESTED_NOT_PHYSICALLY_VERIFIED'}
    return None
