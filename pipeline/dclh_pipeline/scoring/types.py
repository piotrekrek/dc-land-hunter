"""Inputs and outputs of the scoring engine (brief section 6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from dclh_pipeline.model.provenance import Confidence


class ZoningKind(StrEnum):
    MPZP_PRODUCTION = "mpzp_production"  # MPZP with P, PU, P/U, U/P (also E or technical infrastructure)
    # plan ogólny, "strefa gospodarcza". Its APP symbol is SP; the name predates the check on real data.
    PLAN_OGOLNY_SG = "plan_ogolny_SG"
    PROCEDURE_IN_PROGRESS = "procedure_in_progress"
    UNKNOWN = "unknown"  # no plan found: unknown, not bad (the Rejestr Urbanistyczny is incomplete)
    OTHER = "other"


# Planning path facts (`model/planning.py`): the value of `SiteFeatures.planning_path` and `.in_ouz`.
PATH_MPZP_IN_FORCE = "mpzp_in_force"  # MPZP obowiązuje
PATH_MPZP_OR_ZPI = "mpzp_or_zpi"  # potrzebny MPZP lub ZPI (outside the OUZ, no MPZP)
PATH_WZ_POSSIBLE = "wz_possible"  # WZ możliwa (inside the OUZ, no MPZP)
IN_OUZ_YES, IN_OUZ_NO, IN_OUZ_PARTIAL = "yes", "no", "partial"
# `SiteFeatures.gmina_plan_ogolny`: does the site's gmina have a plan ogólny in force (the RU act list).
GMINA_PLAN_IN_FORCE, GMINA_PLAN_NONE = "in_force", "none"


class GridBadge(StrEnum):
    """How much to trust the grid score (brief section 6.2)."""

    PUBLISHED = "Opublikowana moc"  # DSO published headroom for this GPZ (verified)
    PROXY = "Bliskość sieci"  # distance proxy (estimated)
    NONE = "Brak danych"  # no grid data at all


@dataclass(frozen=True)
class Fact[T]:
    """A measured or derived value with its provenance. `None` instead of a Fact means "not available"."""

    value: T
    source_id: str
    as_of: datetime | None = None
    confidence: Confidence = Confidence.ESTIMATED


@dataclass(frozen=True)
class SiteFeatures:
    """Everything the scorer knows about a site. A field left as None is *missing*, never "zero"."""

    # land
    area_ha: Fact[float] | None = None
    compactness: Fact[float] | None = None  # Polsby-Popper, 0..1
    parcel_count: Fact[int] | None = None
    expansion_ha: Fact[float] | None = None
    # grid
    dist_line110_km: Fact[float] | None = None
    dist_gpz110_km: Fact[float] | None = (
        None  # nearest GPZ that can be a connection point (operator or unknown)
    )
    dist_gpz110_operator_km: Fact[float] | None = None  # nearest operator_gpz (full weight in the score)
    dist_gpz110_unknown_km: Fact[float] | None = None  # nearest GPZ of unknown class (reduced weight)
    # Second-nearest operator GPZ: a backup feed from another station. Informational, not scored (B2).
    dist_second_gpz_km: Fact[float] | None = None
    dist_other_station_km: Fact[float] | None = None  # nearest generator/customer 110 kV station
    other_station_class: Fact[str] | None = None  # its class: "generator" or "customer"
    other_station_name: Fact[str] | None = None
    # Nearest OSM solar plant of 50 MW or more: distance, name ("" if unnamed) and MW. Informational (B5.1).
    dist_pv_farm_50mw_km: Fact[float] | None = None
    pv_farm_50mw_name: Fact[str] | None = None
    pv_farm_50mw_mw: Fact[float] | None = None
    # Private distribution operators with a licence in the site's gmina (URE register, B5.2): informational.
    osd_private_in_gmina: Fact[str] | None = None  # "Name (110 kV); ...", "" when none found
    osd_private_110kv_in_gmina: Fact[bool] | None = None
    dist_node_220_400_km: Fact[float] | None = None
    independent_110_lines_near: Fact[int] | None = None  # distinct 110 kV lines within the N-1 radius
    dist_pse_planned_station_km: Fact[float] | None = None
    closed_switchyard_nearby: Fact[bool] | None = None
    # DSO capacity data of the nearest GPZ that has any, and which station that is (`published_gpz_fact`).
    published_gpz_headroom_mw: Fact[float] | None = None
    published_gpz: Fact[dict[str, Any]] | None = None
    dist_pse_odb_km: Fact[float] | None = None
    powered_brownfield: Fact[bool] | None = None
    # zoning, connectivity, bonus
    zoning: Fact[ZoningKind] | None = None
    # Planning path after the reform (`model/planning.py`); missing = no plan ogólny in the register.
    in_ouz: Fact[str] | None = None  # yes | no | partial
    planning_path: Fact[str] | None = None  # mpzp_in_force | mpzp_or_zpi | wz_possible
    plan_ogolny_act: Fact[str] | None = None  # resolution number, e.g. "XXXIV/224/2026"
    plan_ogolny_from: Fact[str] | None = None  # ISO date the plan takes effect
    # ISO date the newest MPZP over the site took effect (RU), for the planning-rent flag; any gmina.
    mpzp_from: Fact[str] | None = None
    # in_force | none, from the nationwide act list (`ru_acts`); missing = the list was never fetched.
    gmina_plan_ogolny: Fact[str] | None = None
    zone_max_height_m: Fact[float] | None = None
    zone_max_build_up_pct: Fact[float] | None = None
    zone_min_pbc_pct: Fact[float] | None = None
    zone_max_intensity: Fact[float] | None = None
    dist_telecom_node_km: Fact[float] | None = None
    dist_big_city_km: Fact[float] | None = None
    # Nearest passenger airport (`connectivity.airports`): straight-line km and "Katowice (KTW)". Not scored.
    dist_airport_km: Fact[float] | None = None
    airport_name: Fact[str] | None = None
    dist_heat_network_km: Fact[float] | None = None
    psi_aid_pts: Fact[float] | None = None
    dist_res_cluster_km: Fact[float] | None = None
    dist_rail_km: Fact[float] | None = None  # nearest railway line in use (TAK 1.24), context only
    # Cable route proxy (C5): straight line to the nearest operator GPZ and PSE node with the shares of
    # built-up land, protected areas and forest in a corridor and the crossings of rail, motorways and
    # rivers. Not scored.
    route_corridor: Fact[dict[str, Any]] | None = None
    env_decision_found: Fact[bool] | None = None
    public_seller: Fact[bool] | None = None
    # constraints (share of the site area, 0..100, or booleans / metres)
    protected_nature_pct: Fact[float] | None = None  # Natura 2000, national park, nature reserve
    flood_10_or_1_pct: Fact[float] | None = None
    flood_0_2_pct: Fact[float] | None = None
    mining_area_pct: Fact[float] | None = None  # obszar górniczy
    mining_terrain_pct: Fact[float] | None = None  # teren górniczy
    deposit_overlap_pct: Fact[float] | None = None  # documented mineral deposit (MIDAS layer 0)
    deposit_list: Fact[list[dict[str, str]]] | None = (
        None  # name, mineral, status of each deposit under the site
    )
    forest_pct: Fact[float] | None = None
    soil_class_i_ii_pct: Fact[float] | None = None
    soil_class_iii_pct: Fact[float] | None = None
    on_heritage_register: Fact[bool] | None = None
    residential_min_m: Fact[float] | None = None  # distance to the nearest residential building
    dist_public_road_m: Fact[float] | None = None  # distance to the nearest public road (profiles only)
    residential_clear_ha: Fact[float] | None = None  # largest part of the site beyond the housing threshold
    # Existing buildings of any function on the site (BDOT10k): profiles only, no points.
    built_up_pct: Fact[float] | None = None  # share of the site under building footprints
    built_free_ha: Fact[float] | None = None  # largest part of the site clear of every building
    # The site is the unbuilt part of a built-up cluster (`model/free_land.py`); missing on every other site.
    cut_from_built_up: Fact[bool] | None = None
    landscape_park_or_ochk: Fact[bool] | None = None
    # Distance in km to the nearest area of each GDOŚ kind, 0 inside it (TAK question 4.4). Informational,
    # not scored. Missing when the area could lie abroad: GDOŚ stops at the border (`nature_distance_facts`).
    dist_natura2000_km: Fact[float] | None = None  # SOO or OSO
    dist_nature_reserve_km: Fact[float] | None = None
    dist_national_park_km: Fact[float] | None = None
    dist_landscape_park_km: Fact[float] | None = None  # the park itself, not its buffer zone (otulina)
    gas_pipeline_zone: Fact[bool] | None = None
    airport_ols: Fact[bool] | None = None


@dataclass(frozen=True)
class ScoreItem:
    """One explained line of the score breakdown ("dlaczego?")."""

    key: str
    category: str  # grid | zoning | land | connectivity | bonus | penalty
    label_pl: str
    points: float  # contribution to the 0-100 site score (negative for penalties)
    max_points: float
    upside_points: float  # what it would contribute if missing data turned out best-case
    confidence: Confidence
    source_id: str | None
    as_of: datetime | None
    explanation_pl: str
    value: float | str | bool | None = None


@dataclass(frozen=True)
class Exclusion:
    key: str
    reason_pl: str
    mode: str  # exclude | penalty
    penalty_points: float


@dataclass(frozen=True)
class CategoryScore:
    category: str
    points: float
    max_points: float
    upside_points: float


@dataclass(frozen=True)
class SiteScore:
    score: float  # 0-100 after penalties
    upside_score: float  # score if every unknown turned out best-case
    completeness: float  # 0-1: share of scored criteria backed by data
    excluded: bool
    exclusions: list[Exclusion]
    categories: list[CategoryScore]
    items: list[ScoreItem]
    estimated_mw: float | None  # land capacity: area x MW/ha
    project_mw: float | None  # min(land capacity, target_mw): the headline power
    spare_ha: float | None  # land beyond the target project (room for a second phase)
    large_campus: bool
    split_suggested: bool
    grid_badge: GridBadge
    flags_pl: list[str] = field(default_factory=list)
