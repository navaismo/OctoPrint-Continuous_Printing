"""Immutable configuration for the narrow compile-only profile."""
from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class MachineProfile:
    id: str
    min_xyz: Tuple[float, float, float]
    max_xyz: Tuple[float, float, float]
    max_hotend: float
    max_bed: float
    firmware_id: str = "marlin"
    arc_p_circles: Optional[bool] = None
    workspace_planes: Optional[bool] = None
    verified_commands: Tuple[str, ...] = ()
    mesh_verified: bool = False
    home_xyz: Optional[Tuple[float, float, float]] = None


@dataclass(frozen=True)
class Segment:
    path: str
    startup_end: int  # inclusive, one-based
    body_end: int     # inclusive, one-based; remaining lines are shutdown
    insertion_after_layer: int = 1
    advance_after_mm: Optional[float] = None
    adapter: str = "reviewed_ranges"
    transition: Optional[dict] = None


@dataclass(frozen=True)
class ObstacleEnvelope:
    """Unverified physical geometry remains absent until explicitly supplied."""
    printed_geometry: Optional[dict] = None
    fabric_thickness_mm: Optional[float] = None
    fabric_deformation_mm: Optional[float] = None
    magnets: Optional[dict] = None
    clamps_and_fixtures: Optional[dict] = None
    toolhead_and_probe: Optional[dict] = None
    material_outside_bed: Optional[dict] = None
    travel_and_service_zones: Optional[dict] = None
    horizontal_margin_mm: Optional[float] = None
    vertical_margin_mm: Optional[float] = None


@dataclass(frozen=True)
class TransitionPolicy:
    """Symbolic planning only; no element here authorizes machine movement."""
    physical_advance_mm: Optional[float] = None
    longitudinal_overlap_mm: Optional[float] = None
    seam_clearance_mm: Optional[float] = None
    exit_anchor: Optional[Tuple[float, float, float]] = None
    entry_anchor: Optional[Tuple[float, float, float]] = None
    transport_direction: Optional[str] = None
    clearance_height_mm: Optional[float] = None
    parking_position: Optional[Tuple[float, float, float]] = None
    obstacle_envelope: Optional[ObstacleEnvelope] = None
    physically_verified: bool = False
