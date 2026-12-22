"""Firmware command classification; runtime capability remains explicit."""
from dataclasses import dataclass


@dataclass(frozen=True)
class FirmwareProfile:
    identifier: str
    categories: dict
    capability_gated: tuple


MARLIN = FirmwareProfile('marlin', {
    'motion': ('G0', 'G1', 'G2', 'G3', 'G28', 'M84'),
    'extrusion': ('M82', 'M83', 'M221', 'G92'),
    'coordinate': ('G17', 'G21', 'G90', 'G91', 'G92'),
    'thermal': ('M104', 'M109', 'M140', 'M190', 'M106', 'M107'),
    'configuration': ('M201', 'M203', 'M204', 'M205', 'M220', 'M221', 'M413', 'M420'),
    'synchronization': ('M400',),
    'display_metadata': ('M73',),
    'unsupported': ('G20', 'G18', 'G19', 'M200'),
}, ('G17', 'G2/G3 P', 'M73', 'M73_L', 'M413', 'M420', 'M84'))
# Classification only: installed Ender firmware capabilities are not inferred.
ENDER3V3SE = FirmwareProfile('ender3v3se-unverified', dict(MARLIN.categories), MARLIN.capability_gated)
