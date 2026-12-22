"""Check stored Continuous Printing markers and motion-only restrictions."""
import re

_MARKER = re.compile(rb'^;\s*OCP\s+(?:TOTAL_LAYERS|SEGMENT|GLOBAL_LAYER|LOCAL_LAYER|CHECKPOINT)\b', re.I)
_HOST_MARKER = re.compile(rb'^@OCP_(?:SEGMENT|LAYER)\b', re.I)
_PAUSE = re.compile(rb'^@pause\b', re.I)
_SEGMENT = re.compile(rb'^@OCP_SEGMENT\s+\d+\s*$', re.I)
_NUMBER = re.compile(rb'^N\d+\s*', re.I)
_HEAT = re.compile(rb'^M0*(?:104|109|140|141|190|191|303)(?=\s|[A-Z*]|$)', re.I)
_MOTION = re.compile(rb'^G0*(?:0|1|2|3)(?=\s|[XYZEFIJP]|$)', re.I)
_EXTRUSION = re.compile(rb'^(?:M0*(?:82|83)|G0*(?:10|11))(?=\s|[A-Z*]|$)', re.I)
_E_PARAM = re.compile(rb'E\s*[+-]?(?:\d|\.)', re.I)


def _markers(lines):
    for raw in lines:
        line = raw.strip()
        if _MARKER.match(line):
            yield line
        elif _HOST_MARKER.match(line):
            yield line.split(b';', 1)[0].strip()
        elif _PAUSE.match(line):
            yield b'@pause'


def dry_run_safe(lines):
    for raw in lines:
        code = _NUMBER.sub(b'', raw.split(b';', 1)[0].strip())
        if _HEAT.match(code) or _EXTRUSION.match(code):
            return False
        if (_MOTION.match(code) or re.match(rb'^G0*92(?=\s|[A-Z*]|$)', code, re.I)) and _E_PARAM.search(code):
            return False
    return True


def verify(original, stored, dry_run=False):
    """Allow preprocessing while requiring the job markers and pauses to survive."""
    expected = list(_markers(original.splitlines()))
    if not expected or not any(_SEGMENT.match(x) for x in expected) or b'@pause' not in expected:
        return False, 'compiler output is missing Continuous Printing markers or pause checkpoints'
    markers = []
    size = 0
    for line in stored:
        size += len(line)
        markers.extend(_markers((line,)))
        if dry_run and not dry_run_safe((line,)):
            return False, 'dry run contains heating or extrusion commands'
    if not size:
        return False, 'stored output is empty'
    if markers != expected:
        return False, 'Continuous Printing markers or pause checkpoints were changed'
    return True, 'required markers and pause checkpoints preserved'
