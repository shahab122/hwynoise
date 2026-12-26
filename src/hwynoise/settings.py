"""Settings: the state's noise rules and this model's assumptions.

`Criteria` holds a state DOT's noise abatement rules. `Settings` holds everything else. Every value
marked ASSUMPTION is a choice of this study and should be justified or replaced in any report.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

FT = 0.3048


@dataclass(frozen=True)
class Criteria:
    """A state DOT's numeric noise abatement criteria (worst-hour Leq, dB(A))."""
    state: str
    source: str
    impact_dba: float                 # residential approach criterion
    benefit_db: float                 # reduction that counts a receptor as benefited
    min_impacted_benefited: int       # feasibility: impacted receptors that must be benefited
    design_goal_db: float             # reduction that at least one benefited receptor must reach
    cost_per_sqft: float              # wall unit cost used in the reasonableness test
    max_cost_per_benefited: float     # cost limit per benefited receptor
    shoulder_heights_ft: tuple = (10, 12, 14)   # standard shoulder-mounted wall heights
    shoulder_source: str = ""


CRITERIA = {
    "FL": Criteria(
        state="FL",
        source="FDOT PD&E Manual, Part 2, Chapter 18 (effective July 31, 2024); $64,000 per benefited receptor "
               "and $40 per square foot as of December 2026",
        impact_dba=66.0, benefit_db=5.0, min_impacted_benefited=2, design_goal_db=7.0,
        cost_per_sqft=40.0, max_cost_per_benefited=64000.0,
        shoulder_heights_ft=(10, 12, 14),
        shoulder_source="FDOT Standard Plans Index 521-511, Concrete Barrier/Noise Wall"),
}


@dataclass(frozen=True)
class Settings:
    criteria: Criteria = field(default_factory=lambda: CRITERIA["FL"])

    # Which roads count as highways
    min_speed_mph: float = 55
    min_aadt: float = 30000
    # "all": every road meeting the speed and traffic rule (the paper's rule).
    # "limited": only roads FDOT records as full or partial access control, plus roads it has no record for.
    road_access: str = "all"
    # Openings in walls along roads without access control (side streets and driveways; see gaps.py)
    wall_gaps: bool = True
    gap_street_m: float = 20.0          # opening for a side street (pavement plus curb returns)
    gap_driveway_m: float = 8.0         # opening for a driveway
    min_wall_piece_m: float = 15.0      # shorter pieces between openings are not built
    gap_corridor_m: float = 25.0        # side streets are found where they enter this distance of the centerline
    gap_connector_m: float = 120.0      # how far out a side street is followed to see which walls it crosses
    gap_parallel_m: float = 60.0        # a road inside the corridor for longer than this runs along it, not into it
    gap_min_angle_deg: float = 35.0     # side streets meet the road at least this steeply
    driveway_frontage_m: float = 45.0   # parcels this close to the centerline can front the road
    driveway_corner_m: float = 10.0     # a local street this much farther away still counts as the parcel's access
    driveway_spacing_m: float = 25.0    # driveways on the same side of the road are at least this far apart

    # Receptors and traffic (ASSUMPTIONS)
    receptor_buffer_m: float = 300        # only homes within this distance of a highway
    min_receptor_dist_m: float = 15       # closer points are treated as 15 m away
    ground_alpha: float = 0.5             # 0.5 = soft ground (grass), 0 = hard ground
    peak_truck_ratio: float = 0.5         # truck share in the peak hour / daily truck share
    medium_truck_share: float = 0.4       # medium trucks as a share of all trucks
    max_veh_per_lane: float = 1600        # rough cap standing in for LOS C volume
    default_k_factor: float = 8.0         # peak-hour share of AADT (%) where the data has none
    row_shielding: bool = True            # reduce noise at homes behind other homes
    default_barrier_ft: float = 14        # existing walls with no height in the inventory

    # Homes (ASSUMPTIONS)
    multi_unit_min: int = 10              # units at one point that make a multi-unit building
    multi_share: float = 0.5              # hotspots above this multi-unit share form their own group
    mh_units_per_acre: float = 8          # mobile home parks with no unit count
    spread_spacing_m: float = 40          # parcels over 1 acre are spread over points this far apart
    high_rise_min_units: int = 50         # likely mid- or high-rise parcels: walls not assessed
    high_rise_units_per_acre: float = 80

    # Hotspots and walls
    cluster_eps_m: float = 150            # homes closer than this join the same hotspot
    barrier_heights_ft: tuple = (10, 14, 18, 22)
    barrier_extensions_m: tuple = (0, 60, 120)
    barrier_extension_factors: tuple = (1, 2, 4)
    max_extension_m: float = 600
    barrier_offset_m: tuple = (22, 45)    # allowed distance of a new ground-mounted wall from the centerline
    shoulder_walls: bool = True
    shoulder_extra_m: float = 6           # outside shoulder plus half the median (ASSUMPTION)
    cover_share: float = 0.9              # cheapest passing design that protects this share of the best one

    # Uncertainty and checks
    model_sd_db: float = 2.5
    aadt_cv: float = 0.10
    n_draws: int = 500
    wall_probe_m: float = 100             # a recommended wall counts if within this distance of the road
    seed: int = 42

    # Noise model numerics
    rmax_m: float = 1000.0                # road pieces farther than this are ignored
    piece_m: float = 15.0                 # road piece length

    @property
    def shoulder_max_ft(self) -> float:
        return max(self.criteria.shoulder_heights_ft)

    def with_(self, **kw) -> "Settings":
        """A copy with some values changed, e.g. settings.with_(mh_units_per_acre=12)."""
        return replace(self, **kw)


def for_state(state: str = "FL", **kw) -> Settings:
    state = state.upper()
    if state not in CRITERIA:
        raise ValueError(f"No noise criteria for state '{state}' yet. Available: {', '.join(CRITERIA)}")
    return Settings(criteria=CRITERIA[state], **kw)
