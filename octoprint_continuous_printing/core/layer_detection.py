"""Reviewed layer annotations, cross-checked against simulated deposition."""
import re
from .parser import ValidationError

MARKER = re.compile(r'^OCP_LAYER:([1-9]\d*)$')


def boundary(lines, target, movements):
    layers = []
    for index, line in enumerate(lines):
        match = MARKER.fullmatch(line.comment)
        if match:
            layers.append((index, int(match.group(1))))
    if [n for _, n in layers] != list(range(1, len(layers) + 1)):
        raise ValidationError('layer markers must be consecutive and start at 1')
    if not isinstance(target, int) or isinstance(target, bool) or target < 1 or target >= len(layers):
        raise ValidationError('insertion requires a marked layer and a subsequent layer')
    if any(movements[i] is not None for i in range(layers[0][0])):
        raise ValidationError('deposition before first layer marker is ambiguous')
    prior_z = None
    for i, (start, _) in enumerate(layers):
        end = layers[i + 1][0] if i + 1 < len(layers) else len(lines)
        deposits = [m for m in movements[start:end] if m is not None]
        if not deposits:
            raise ValidationError('each marked layer must contain deposition motion')
        heights = {round(m, 7) for m in deposits}
        if len(heights) != 1:
            raise ValidationError('deposition at multiple Z heights in one layer is ambiguous')
        z = deposits[0]
        if prior_z is not None and z <= prior_z + 1e-7:
            raise ValidationError('layer deposition heights must increase')
        prior_z = z
    return layers[target][0], len(layers)
