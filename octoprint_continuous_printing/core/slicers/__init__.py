"""Slicer-neutral metadata and reviewed-range adapters."""
from dataclasses import dataclass, replace
from typing import Optional, Protocol, Tuple
from ..layer_detection import boundary
from ..parser import ValidationError


@dataclass(frozen=True)
class SegmentMetadata:
    adapter: str
    startup_end: int
    body_end: int
    insertion_index: int
    layer_count: int
    thumbnails: Tuple[str, ...] = ()
    slicer_version: Optional[str] = None


class SlicerAdapter(Protocol):
    def analyze(self, lines, segment, states) -> SegmentMetadata: ...


class ReviewedRangesAdapter:
    def analyze(self, lines, segment, states):
        body = lines[segment.startup_end:segment.body_end]
        split, count = boundary(body, segment.insertion_after_layer, states)
        return SegmentMetadata('reviewed_ranges', segment.startup_end, segment.body_end, split, count)


class OrcaSlicerAdapter:
    def analyze(self, lines, segment, states):
        from .orca import inspect
        evidence = inspect('\n'.join(line.raw for line in lines))
        if segment.startup_end != evidence.proposed_startup_end:
            raise ValidationError('Orca startup boundary must be reviewed at the first layer marker')
        if not evidence.layer_lines[-1] <= segment.body_end < evidence.executable_end:
            raise ValidationError('Orca body end must be explicitly reviewed after the last layer and before executable end')
        labels = {number: i + 1 for i, number in enumerate(evidence.layer_lines)}
        body = [replace(line, comment='OCP_LAYER:%d' % labels[line.number])
                if line.number in labels else line
                for line in lines[segment.startup_end:segment.body_end]]
        split, count = boundary(body, segment.insertion_after_layer, states)
        for i, marker in enumerate(evidence.layer_lines):
            start = marker - segment.startup_end - 1
            end = evidence.layer_lines[i + 1] - segment.startup_end - 1 if i + 1 < count else len(body)
            deposits = [z for z in states[start:end] if z is not None]
            if not deposits or abs(deposits[0] - evidence.layer_z[i]) > 1e-6:
                raise ValidationError('Orca Z metadata disagrees with simulated deposition')
        return SegmentMetadata('orca', segment.startup_end, segment.body_end, split, count,
                               tuple('%dx%d' % (t['width'], t['height']) for t in evidence.thumbnails), evidence.version)
