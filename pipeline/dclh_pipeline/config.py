"""Typed loaders for `config/scoring.yaml` and `config/sources.yaml`."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from dclh_pipeline.settings import get_settings


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --------------------------------------------------------------------------- scoring.yaml


class Target(_Model):
    mw_min: float
    target_mw: float = Field(gt=0)
    mw_per_ha: float = Field(gt=0)
    ha_min: float = Field(gt=0)
    ha_ideal: tuple[float, float]
    large_campus_mw: float
    large_site_split_ha: float
    pue: float = Field(default=1.25, ge=1)  # IT power = project MW / PUE (display only, no score impact)

    @model_validator(mode="after")
    def _ranges(self) -> Target:
        lo, hi = self.ha_ideal
        if not lo < hi <= self.large_site_split_ha:
            raise ValueError("target.ha_ideal must be (low, high) with low < high <= large_site_split_ha")
        if self.target_mw < self.mw_min:
            raise ValueError("target.target_mw must be at least target.mw_min")
        return self


class HardFilter(_Model):
    mode: Literal["exclude", "penalty"]
    penalty_points: float = Field(ge=0)
    threshold_pct: float | None = Field(default=None, ge=0, le=100)
    threshold_m: float | None = Field(default=None, ge=0)
    # An overlap under this many hectares is a geometry sliver and does not fire the filter (area known).
    min_ha: float | None = Field(default=None, ge=0)


class Weights(_Model):
    grid: float = Field(ge=0)
    zoning: float = Field(ge=0)
    land: float = Field(ge=0)
    connectivity: float = Field(ge=0)
    bonus: float = Field(ge=0)

    @model_validator(mode="after")
    def _sum_is_100(self) -> Weights:
        total = self.grid + self.zoning + self.land + self.connectivity + self.bonus
        if abs(total - 100) > 1e-6:
            raise ValueError(f"weights must sum to 100, got {total:g}")
        return self


class GridParams(_Model):
    line110_km_full: float
    line110_km_zero: float
    gpz110_km_full: float
    gpz110_km_zero: float
    two_independent_110_lines_within_km: float
    node_220_400_km_bonus: float
    planned_pse_load_station_km_bonus: float
    closed_switchyard_penalty: float
    published_gpz_headroom_bonus: float
    pse_odb_nearby_km: float
    powered_brownfield_bonus: float
    # Phase 3: a published GPZ counts for a site within this radius;
    # a closed switchyard counts within its own radius.
    published_gpz_km: float = Field(default=5.0, gt=0)
    closed_switchyard_km: float = Field(default=3.0, gt=0)
    # Fuzzy GPZ name matches below this score (0–100) are not used; manual mappings always are.
    gpz_match_min_score: float = Field(default=90.0, ge=0, le=100)
    # Share of the GPZ distance points a station of unknown class earns (an operator GPZ earns all of them,
    # a generator or customer station none). 1.0 switches the class off.
    unknown_station_weight: float = Field(default=0.5, ge=0, le=1)
    # A generator/customer station this close is shown as a context line (cable pooling, PPA); no points.
    other_station_context_km: float = Field(default=3.0, gt=0)

    @model_validator(mode="after")
    def _ranges(self) -> GridParams:
        if not self.line110_km_full < self.line110_km_zero:
            raise ValueError("grid.line110_km_full must be below line110_km_zero")
        if not self.gpz110_km_full < self.gpz110_km_zero:
            raise ValueError("grid.gpz110_km_full must be below gpz110_km_zero")
        return self


class ZoningPoints(_Model):
    mpzp_production: float = Field(ge=0, le=100)
    plan_ogolny_SG: float = Field(ge=0, le=100)
    # A zone that allows production, but the site lies outside the OUZ and has no MPZP: only an MPZP or ZPI
    # leads to a permit (12–24 months), so it scores below `plan_ogolny_SG` and above `procedure_in_progress`.
    zone_allows_dc_outside_ouz: float = Field(ge=0, le=100)
    procedure_in_progress: float = Field(ge=0, le=100)
    unknown: float = Field(ge=0, le=100)
    other: float = Field(ge=0, le=100)


class LandParams(_Model):
    compactness_min: float = Field(ge=0, le=1)
    parcels_full: int = Field(ge=1)
    parcels_zero: int = Field(ge=1)
    expansion_ha_bonus_per_10ha: float = Field(ge=0)

    @model_validator(mode="after")
    def _ranges(self) -> LandParams:
        if not self.parcels_full < self.parcels_zero:
            raise ValueError("land.parcels_full must be below parcels_zero")
        return self


class Airport(_Model):
    """A passenger airport with scheduled traffic: IATA code, Polish short name and its OSM point (WGS84)."""

    iata: str = Field(pattern=r"^[A-Z]{3}$")
    name: str = Field(min_length=1)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class ConnectivityParams(_Model):
    telecom_node_km_full: float
    telecom_node_km_zero: float
    city_km_full: float
    city_km_zero: float
    cities: list[str]
    # Informational, no points: `dist_airport_km` to the nearest of these (TAK question 1.26).
    airports: list[Airport] = []
    airports_as_of: date | None = None  # when the list and its points were last checked

    @model_validator(mode="after")
    def _ranges(self) -> ConnectivityParams:
        if not self.telecom_node_km_full < self.telecom_node_km_zero:
            raise ValueError("connectivity.telecom_node_km_full must be below telecom_node_km_zero")
        if not self.city_km_full < self.city_km_zero:
            raise ValueError("connectivity.city_km_full must be below city_km_zero")
        return self


class BonusParams(_Model):
    heat_network_km: float
    heat_network_pts: float
    res_cluster_pts: float
    psi_aid_max_pts: float
    psi_aid_full_pct: float = Field(
        gt=0
    )  # the aid rate that earns psi_aid_max_pts (top of the 2022–2027 map)
    res_cluster_km: float
    env_decision_found: float
    public_seller: float
    # A documented mineral deposit under the site sets the PSI bonus to 0 (flagged "do weryfikacji").
    deposit_cancels_psi: bool = False


class Penalties(_Model):
    flood_0_2pct: float
    landscape_park_or_ochk: float
    mining_terrain: float
    mineral_deposit: float
    soil_class_III_pct_over_30: float
    residential_near: float  # home closer than RESIDENTIAL_PENALTY_M (engine.py); was residential_100_300m
    gas_pipeline_zone: float
    airport_ols: float


class Proxies(_Model):
    """Settings of the OSM proxies for penalties that have no public source (`sources/osm_infra.py`)."""

    gas_zone_m: float = Field(default=15.0, gt=0)  # a site this close to a gas pipeline is in its zone
    runway_min_m: float = Field(default=400.0, ge=0)  # shorter runways (farm strips) get no OLS


class Route(_Model):
    """Cable route proxy (C5, `route_corridor`): a straight line to the nearest GPZ and PSE node."""

    corridor_m: float = Field(default=200.0, gt=0)  # total width of the corridor around the line
    # A longer route gets its length only, no shares or crossings. OSM areas are read this far around
    # a powiat, so every corridor that is measured lies inside the data.
    max_km: float = Field(default=30.0, gt=0)


class Prefilter(_Model):
    line110_km: float = Field(gt=0)
    gpz110_km: float = Field(gt=0)
    node_220_400_km: float = Field(gt=0)


class SearchParams(_Model):
    # EGiB carries no land use, so without zoning the search drops town lots by size before clustering.
    min_parcel_ha: float = Field(default=1.0, ge=0)
    # KIUG soil-class sample points per kept site (about one per 2 ha); each is one request at 1 per second.
    soil_points_per_site: int = Field(default=5, ge=1)
    # Search funnel (PLAN.md): "inline" asks KIUG and KIMPZP for every kept site during the search; "deferred"
    # skips them (level 1, about 40% of the time) and leaves them to the `deepen` job (level 2).
    sampling: Literal["inline", "deferred"] = "inline"
    # Join land on both sides of a powiat border into one site (`joining.py`; owner's decision 30.12.2026).
    join_across_powiats: bool = False
    # Rate the unbuilt part of a built-up cluster as a site of its own (`free_land.py`; owner, 2.01.2027).
    split_free_land: bool = False


class Funnel(_Model):
    """Stored sites that get level 2 of the search funnel (KIUG soil, KIMPZP zoning; PLAN.md F2)."""

    verified: bool = False
    # A site qualifies when it is not red in every profile and scores at least this (watched and pipeline
    # sites and sites asked for on demand qualify whatever they score).
    min_score: float = Field(default=50.0, ge=0, le=100)
    max_age_days: int = Field(default=180, ge=1)  # a site deepened more recently than this is skipped
    # The nightly `deepen` job runs first, for at most this long; the searches get the rest of the window
    night_hours: float = Field(default=2.0, gt=0, le=8)
    on_demand_per_user_per_day: int = Field(
        default=10, ge=1
    )  # "Sprawdź glebę i plan" clicks per user and day


class Grid60(_Model):
    """Distances (km) at which the grid near a small plot can likely carry 60 MW. A proxy, not capacity."""

    strong_gpz110_km: float = Field(default=1.0, gt=0)
    strong_min_110_lines: int = Field(default=2, ge=1)  # within grid.two_independent_110_lines_within_km
    strong_node_km: float = Field(default=3.0, gt=0)
    possible_gpz110_km: float = Field(default=2.0, gt=0)
    possible_line110_km: float = Field(default=0.5, gt=0)


class SmallSites(_Model):
    """Small plots (up to 2 ha) where the grid, not the land, carries the 60 MW (PLAN.md)."""

    ha_min: float = Field(default=0.5, gt=0)
    ha_max: float = Field(default=2.0, gt=0)
    grid60: Grid60 = Grid60()

    @model_validator(mode="after")
    def _range(self) -> SmallSites:
        if not self.ha_min < self.ha_max:
            raise ValueError("small.ha_min must be below small.ha_max")
        return self


class AreaZone(_Model):
    """A circle where a lower minimum area applies (TAK Partners checklist v1.6: 5 ha within about 50 km of
    Warsaw). A standard site is in the zone when its centroid is within `radius_km` of `centre_2180`
    (EPSG:2180, x = easting, y = northing; plain distance in the plane)."""

    name: str
    centre_2180: tuple[float, float]
    radius_km: float = Field(gt=0)
    ha_min: float = Field(gt=0)
    # Density in the zone, so the target project still fits the smaller minimum (60 MW on 5 ha = 12 MW/ha).
    # None keeps target.mw_per_ha.
    mw_per_ha: float | None = Field(default=None, gt=0)


class ConnectionCost(_Model):
    legal_basis: str
    verified: bool
    application_fee_pln_per_kw: float
    application_fee_max_pln: float
    advance_pln_per_kw: float
    advance_max_pln: float
    security_pln_per_kw: float
    security_applies_up_to_mw: float
    conditions_valid_months: int
    line_pln_per_km: float = Field(default=4_000_000, ge=0)
    cable_pln_per_km: float = Field(default=6_700_000, ge=0)


class ConnectionTiming(_Model):
    """Indicative connection timing (expert meetings 07.12 and 10.12.2026): conditions in days, the rest
    in months. Lead times are the same for 110 kV (DSO) and 220/400 kV (PSE)."""

    conditions_days: int = Field(default=150, gt=0)
    build_months_min: int = Field(default=6, gt=0)
    build_months_max: int = Field(default=12, gt=0)
    design_permits_months: int = Field(default=12, gt=0)
    mpzp_change_months_max: int = Field(default=36, gt=0)
    transformer_lead_months: int = Field(default=24, gt=0)
    cable_lead_months: int = Field(default=18, gt=0)
    switchgear_lead_months: int = Field(default=18, gt=0)

    @model_validator(mode="after")
    def _min_not_above_max(self) -> ConnectionTiming:
        if self.build_months_min > self.build_months_max:
            raise ValueError("connection_timing: build_months_min is above build_months_max")
        return self


class Pse100(_Model):
    """Rules of the "PSE 100+" beta view (`/stacje`; PLAN.md E1-E5). From the instruction of 16.12.2026, which
    waits for acceptance: every value is configurable and shown on the page. Not scoring."""

    verified: bool = False
    max_km: float = Field(default=20.0, gt=0)  # a station counts for sites within this distance
    min_mw: float = Field(default=100.0, ge=0)  # the mode applies from this connection power
    voltage_110_qualifies: bool = False  # 110 kV alone does not qualify
    published_capacity_required: bool = False  # PSE publishes nothing for loads: no data is no exclusion
    # Independent PSE stations within `max_km` a site needs (owner, 19.12.2026: you can't tap a line, you
    # connect to a station, so "two independent lines" means two stations).
    min_stations: int = Field(default=2, ge=1, le=2)
    # One station this close is enough for "Warunkowo", never "Warto" (owner, 2.01.2027); 0 = always two.
    single_station_max_km: float = Field(default=0.0, ge=0)
    # The second station counts as independent only this far from the first (OSM can hold one substation as
    # two points, e.g. Świebodzice 329 m apart); else the next station beyond this distance is the second.
    min_station_separation_km: float = Field(default=1.0, ge=0)
    # The OSM line count on a station row is information only (estimated), never a rule or a ranking key.
    line_min_voltage_kv: float = Field(default=220.0, gt=0)
    line_end_within_m: float = Field(
        default=300.0, gt=0
    )  # a line "enters" when one of its ends is this close
    years_to_power: tuple[int, int] = (3, 4)  # for DSO and PSE alike
    station_classes: tuple[Literal["operator_gpz", "customer", "generator", "unknown"], ...] = (
        "operator_gpz",
    )
    best_sites: int = Field(default=5, ge=1, le=50)  # sites shown per station in the table row
    ranking: tuple[
        Literal["promising_sites", "to_verify_ha", "two_station_ha", "qualifying_ha", "best_score"], ...
    ] = ("promising_sites", "to_verify_ha", "best_score")


class RcnParams(_Model):
    """RCN land-price comparables (informational, no score impact). Agricultural sales under half a hectare
    are mostly building plots tagged `gruntyRolne`, so they are left out of the agricultural group."""

    min_area_ha_agricultural: float = Field(default=0.5, ge=0)
    min_area_ha_other: float = Field(default=0.1, ge=0)
    radius_km: float = Field(default=10, gt=0)
    months: int = Field(default=36, gt=0)
    min_count: int = Field(default=5, gt=0)
    outlier_factor: float = Field(default=10, gt=0)
    # Plausible agricultural median (zł/m²) of a powiat or the AOI; outside it the RCN import fails.
    sanity_agri_median_zl_m2: tuple[float, float] = (0.5, 500.0)


class Rtb(_Model):
    """Thresholds of the RTB workstream proposal (`rtb.py`). Distances in km, shares in percent."""

    line110_acceptable_km: float = Field(default=3.0, gt=0)  # power: a 110 kV line this close is acceptable
    gpz110_acceptable_km: float = Field(default=5.0, gt=0)  # power: so is a GPZ with 110 kV this close
    node_220_400_km: float = Field(default=25.0, gt=0)  # power: node needed above target.large_campus_mw
    parcels_yellow_over: int = Field(default=10, ge=1)  # land: more parcels than this is yellow
    forest_yellow_pct: float = Field(default=10.0, ge=0, le=100)  # environment: forest above this is yellow
    soil_iii_yellow_pct: float = Field(default=30.0, ge=0, le=100)  # environment: soil class III above this
    residential_yellow_m: float = Field(default=400.0, ge=0)  # environment: housing closer than this
    # B5.3: sites of this voivodeship within `choczewo_km` of the Choczewo 400 kV station (OSM way 1119590976,
    # key = way id + WAY_ID_OFFSET as in `substations`) get a power note. Informational only.
    choczewo_station_osm_id: int = 1_001_119_590_976
    choczewo_voivodeship_teryt: str = "22"  # Pomorskie
    choczewo_km: float = Field(default=60.0, gt=0)


class Stations(_Model):
    """Information on PSE station rows (`/stacje`, MCP, map popup); never a rule or a ranking key."""

    verified: bool = False
    res_km: float = Field(default=30.0, gt=0)  # wind and PV capacity within this distance of a PSE node


class Queue(_Model):
    """Level 0 of the search funnel (PLAN.md F0): the order of never-searched powiats.

    Each count is capped, so one rich powiat cannot outrank the rest on a single signal. A prospect score,
    never a site score."""

    verified: bool = False
    node_km: float = Field(
        default=20.0, ge=0
    )  # PSE 220/400 kV operator nodes in or within this of the powiat
    node_weight: float = Field(default=10.0, ge=0)
    node_cap: int = Field(default=3, ge=1)
    gpz_weight: float = Field(default=2.0, ge=0)  # operator 110 kV GPZ (with a medium-voltage level) inside
    gpz_cap: int = Field(default=10, ge=1)
    brownfield_weight: float = Field(
        default=3.0, ge=0
    )  # customer-owned 110 kV stations inside: powered brownfields
    brownfield_cap: int = Field(default=3, ge=1)


class ScoringConfig(_Model):
    target: Target
    hard_filters: dict[str, HardFilter]
    weights: Weights
    grid: GridParams
    zoning: ZoningPoints
    land: LandParams
    connectivity: ConnectivityParams
    bonus: BonusParams
    penalties: Penalties
    proxies: Proxies = Proxies()
    route: Route = Route()
    prefilter: Prefilter
    search: SearchParams = SearchParams()
    funnel: Funnel = Funnel()
    small: SmallSites = SmallSites()
    rcn: RcnParams = RcnParams()
    connection_cost: ConnectionCost
    connection_timing: ConnectionTiming = ConnectionTiming()
    rtb: Rtb = Rtb()
    pse100: Pse100 = Pse100()
    stations: Stations = Stations()
    queue: Queue = Queue()
    area_zones: tuple[AreaZone, ...] = ()

    @model_validator(mode="after")
    def _zones_below_minimum(self) -> ScoringConfig:
        for z in self.area_zones:
            if not self.search.min_parcel_ha <= z.ha_min <= self.target.ha_min:
                raise ValueError(
                    f"area_zones[{z.name}].ha_min must lie between search.min_parcel_ha and target.ha_min"
                )
        return self


# --------------------------------------------------------------------------- sources.yaml


class OgcProbe(_Model):
    kind: Literal["ogc"]
    service: Literal["WFS", "WMS", "WMTS", "CSW"]
    url: HttpUrl


class HttpProbe(_Model):
    kind: Literal["http"]
    method: Literal["GET", "HEAD"] = "GET"
    url: HttpUrl


class PageProbe(_Model):
    kind: Literal["page"]
    url: HttpUrl
    # Links whose text or href contains one of these (case-insensitive) are reported separately.
    keywords: list[str] = Field(default_factory=list)


class ArcgisProbe(_Model):
    kind: Literal["arcgis"]
    url: HttpUrl


class BrowserAction(_Model):
    """One step to run in the page after it loads: type into a field, press a key, or click."""

    action: Literal["fill", "press", "click"]
    selector: str
    value: str | None = None  # text for fill, key name for press


class BrowserProbe(_Model):
    kind: Literal["browser"]
    url: HttpUrl
    actions: list[BrowserAction] = Field(default_factory=list)


Probe = Annotated[
    OgcProbe | HttpProbe | PageProbe | ArcgisProbe | BrowserProbe,
    Field(discriminator="kind"),
]


class SourceSpec(_Model):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str
    used_for: str
    plan: Literal["mvp", "v2", "manual"]
    cadence: Literal["daily", "weekly", "monthly", "static", "none"]
    core: bool = False
    licence_expected: str | None = None
    notes: str | None = None
    manual_url: HttpUrl | None = None
    probes: list[Probe] = Field(default_factory=list)


class SourceDefaults(_Model):
    rate_limit_per_s: float = Field(gt=0, le=10)
    timeout_s: float = Field(gt=0)


class SourcesConfig(_Model):
    defaults: SourceDefaults
    sources: list[SourceSpec]

    @model_validator(mode="after")
    def _unique_ids(self) -> SourcesConfig:
        ids = [s.id for s in self.sources]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate source ids: {sorted(dupes)}")
        return self

    def get(self, source_id: str) -> SourceSpec:
        for spec in self.sources:
            if spec.id == source_id:
                return spec
        raise KeyError(source_id)

    def by_plan(self, plan: str) -> list[SourceSpec]:
        return [s for s in self.sources if s.plan == plan]


# --------------------------------------------------------------------------- aoi.yaml

# TERYT code length per PRG level (voivodeship 02, powiat 0463, gmina 0463011).
TERYT_LENGTH: dict[str, int] = {"voivodeship": 2, "powiat": 4, "gmina": 7}


class IncludedUnit(_Model):
    level: Literal["voivodeship", "powiat", "gmina"]
    teryt: str
    # For people reading the file. The build matches on level and TERYT only.
    name: str

    @model_validator(mode="after")
    def _teryt_shape(self) -> IncludedUnit:
        if not (self.teryt.isdigit() and len(self.teryt) == TERYT_LENGTH[self.level]):
            raise ValueError(
                f"{self.level} TERYT must be {TERYT_LENGTH[self.level]} digits, got {self.teryt!r}"
            )
        return self


class AoiConfig(_Model):
    include: list[IncludedUnit] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> AoiConfig:
        keys = [(u.level, u.teryt) for u in self.include]
        dupes = {k for k in keys if keys.count(k) > 1}
        if dupes:
            raise ValueError(f"duplicate AOI include units: {sorted(dupes)}")
        return self


# --------------------------------------------------------------------------- profiles.yaml


class Span(_Model):
    """Two ends of a linear ramp; `full` is the good end."""

    full: float = Field(ge=0)
    zero: float = Field(ge=0)


class HousingBuffer(_Model):
    full: float = Field(gt=0)
    min: float = Field(ge=0)

    @model_validator(mode="after")
    def _order(self) -> HousingBuffer:
        if self.min >= self.full:
            raise ValueError("housing_m.min must be below housing_m.full")
        return self


class ProfileWeights(_Model):
    housing: float = Field(ge=0)
    gpz110: float = Field(ge=0)
    headroom: float = Field(ge=0)
    soil: float = Field(ge=0)
    pse_station: float = Field(default=0.0, ge=0)  # PSE 100+ only; a weight of 0 leaves the input out


class ProfileSpec(_Model):
    label_pl: str
    min_area_ha: float = Field(gt=0)
    zoning_other: Literal["block", "check"]
    housing_m: HousingBuffer
    gpz110_km: Span
    headroom_mw: Span
    pse_km: Span | None = None  # distance to the nearest PSE station, for `weights.pse_station`
    min_mw: float | None = None  # PSE 100+: min_area_ha is this power over the density, also in an area zone
    weights: ProfileWeights

    @model_validator(mode="after")
    def _spans(self) -> ProfileSpec:
        if self.gpz110_km.full >= self.gpz110_km.zero:
            raise ValueError("gpz110_km.full must be below gpz110_km.zero")
        if self.headroom_mw.full <= self.headroom_mw.zero:
            raise ValueError("headroom_mw.full must be above headroom_mw.zero")
        if self.weights.pse_station and self.pse_km is None:
            raise ValueError("weights.pse_station needs pse_km")
        if self.pse_km is not None and self.pse_km.full >= self.pse_km.zero:
            raise ValueError("pse_km.full must be below pse_km.zero")
        return self


class ProfileHard(_Model):
    protected_nature_pct_over: float = Field(ge=0, le=100)
    protected_nature_min_ha: float = Field(ge=0)
    flood_pct_over: float = Field(ge=0, le=100)
    forest_pct_over: float = Field(ge=0, le=100)
    forest_min_ha: float = Field(ge=0)
    mining_area_pct_over: float = Field(ge=0, le=100)
    heritage_register: bool
    built_up_pct_over: float = Field(ge=0, le=100)  # share of the site under existing buildings that blocks


class ProfileThresholds(_Model):
    green: float = Field(ge=0, le=100)
    yellow: float = Field(ge=0, le=100)

    @model_validator(mode="after")
    def _order(self) -> ProfileThresholds:
        if self.yellow >= self.green:
            raise ValueError("thresholds.yellow must be below thresholds.green")
        return self


class ProfilesConfig(_Model):
    hard: ProfileHard
    thresholds: ProfileThresholds
    # A soft-score input with no data: `neutral` counts it as 50 and decides on that score; `verify` decides
    # only on what is certain, and a gap that decides a threshold is a check to do.
    unknown_inputs: Literal["neutral", "verify"] = "neutral"
    profiles: dict[Literal["built", "container", "pse100"], ProfileSpec]

    @model_validator(mode="after")
    def _all(self) -> ProfilesConfig:
        if set(self.profiles) != {"built", "container", "pse100"}:
            raise ValueError("profiles must define exactly 'built', 'container' and 'pse100'")
        return self


# --------------------------------------------------------------------------- loaders


def _read_yaml(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_scoring(path: Path | None = None) -> ScoringConfig:
    path = path or get_settings().config_dir / "scoring.yaml"
    return ScoringConfig.model_validate(_read_yaml(path))


def load_profiles(path: Path | None = None) -> ProfilesConfig:
    path = path or get_settings().config_dir / "profiles.yaml"
    data = _read_yaml(path)
    pse = (data.get("profiles") or {}).get("pse100")
    if pse is not None and "min_area_ha" not in pse:
        # The PSE 100+ profile's land minimum follows its power: min_mw / density (scoring.yaml), not a number
        # of its own. The scoring file sits next to the profiles file.
        scoring = load_scoring(path.with_name("scoring.yaml"))
        pse["min_area_ha"] = scoring.pse100.min_mw / scoring.target.mw_per_ha
        pse["min_mw"] = scoring.pse100.min_mw
    return ProfilesConfig.model_validate(data)


def load_sources(path: Path | None = None) -> SourcesConfig:
    path = path or get_settings().config_dir / "sources.yaml"
    return SourcesConfig.model_validate(_read_yaml(path))


def load_aoi_config(path: Path | None = None) -> AoiConfig:
    path = path or get_settings().config_dir / "aoi.yaml"
    return AoiConfig.model_validate(_read_yaml(path) or {})
