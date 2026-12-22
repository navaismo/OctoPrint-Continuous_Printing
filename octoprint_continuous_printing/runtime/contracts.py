"""Execution contract and conservative simulated thermal and transport policies."""
from dataclasses import dataclass
from typing import Optional
from ..core.manifest import validate_manifest
from ..core.conditional import validate_ir_manifest


class RuntimeErrorState(RuntimeError):
    pass


@dataclass(frozen=True)
class ThermalPolicy:
    printing_c: Optional[float] = None
    standby_c: Optional[float] = None
    bed_c: Optional[float] = None
    retain_bed: Optional[bool] = None
    max_wait_seconds: Optional[float] = None
    stepper_timeout_seconds: Optional[float] = None

    def __post_init__(self):
        import math
        for value in (self.printing_c, self.standby_c, self.bed_c, self.max_wait_seconds, self.stepper_timeout_seconds):
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
                raise ValueError('policy values must be finite and nonnegative')
        if self.retain_bed is not None and type(self.retain_bed) is not bool:
            raise ValueError('retain_bed must be a boolean or unknown')


@dataclass(frozen=True)
class TransportRequest:
    transition_id: str
    action: str
    displacement_mm: Optional[float] = None
    alignment: Optional[str] = None
    obstacle_clearance: Optional[str] = None
    physically_verified: bool = False

    def __post_init__(self):
        import math
        if not isinstance(self.transition_id, str) or not self.transition_id or not isinstance(self.action, str) or not self.action:
            raise ValueError('transition identity and action are required')
        if self.displacement_mm is not None and (type(self.displacement_mm) not in (int, float) or not math.isfinite(self.displacement_mm)):
            raise ValueError('displacement must be finite or unknown')
        if type(self.physically_verified) is not bool:
            raise ValueError('physical verification must be explicit')


class ManualTransport:
    def __init__(self, request):
        if not isinstance(request, TransportRequest) or not request.transition_id:
            raise ValueError('a transition request is required')
        self.request = request
        self.status = 'PENDING'

    def confirm(self, transition_id, authorized, aligned, clearance):
        if self.status != 'PENDING' or transition_id != self.request.transition_id:
            raise RuntimeErrorState('stale or duplicate transport confirmation')
        if authorized is not True or aligned is not True or clearance is not True:
            raise RuntimeErrorState('authorization, alignment and clearance confirmation required')
        self.status = 'CONFIRMED'

    def cancel(self):
        if self.status == 'PENDING':
            self.status = 'CANCELLED'

    def fail(self):
        if self.status == 'PENDING':
            self.status = 'FAILED'


def inspect_conditional_job(manifest, ir_bytes, report_bytes, source_paths):
    """Check the real IR without altering its blockers or making it executable."""
    import json
    validate_ir_manifest(manifest, ir_bytes, report_bytes, source_paths)
    report = json.loads(report_bytes)
    return {'integrity': 'PASS', 'live_execution_eligible': False,
            'execution_blockers': report['execution_blockers'], 'result': report['result']}


def validate_simulated_fixture(manifest, artifact, source_paths):
    validate_manifest(manifest, artifact, source_paths)
    return True
