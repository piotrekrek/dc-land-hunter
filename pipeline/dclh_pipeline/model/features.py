"""Site features from geometry (brief section 5, steps 3–6): grid distances, zoning, brownfields, constraints.

Everything here is a pure function of EPSG:2180 geometry. Each computed value is a `Fact` that carries
its source_id, as_of and confidence. A layer with no data is `None` (missing), never zero. A loaded layer
with nothing near a site gives a real zero or False.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np
import shapely
from shapely import STRtree, unary_union
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.config import Prefilter, Route, ScoringConfig
from dclh_pipeline.model.gpz_text import station_label
from dclh_pipeline.model.grid import (
    ClassSource,
    StationClass,
    SubstationClass,
    is_plant_operator,
)
from dclh_pipeline.model.osd import OsdLayer, osd_private_facts
from dclh_pipeline.model.planning import PlanOgolnyLayer, PlanRegister, gmina_plan_fact, planning_facts
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.model.psi import PsiLayer, psi_points_fact
from dclh_pipeline.model.sites import FREE_LAND_FLAG, Site
from dclh_pipeline.scoring.types import Fact, SiteFeatures, ZoningKind

V_110 = 110_000
V_220 = 220_000
M_PER_KM = 1000.0

# Constraint layers whose share of the site area is a feature (SiteFeatures field per layer name).
PCT_CONSTRAINTS: dict[str, str] = {
    "protected_nature": "protected_nature_pct",
    "flood_10_or_1": "flood_10_or_1_pct",
    "flood_0_2": "flood_0_2_pct",
    "mining_area": "mining_area_pct",
    "mining_terrain": "mining_terrain_pct",
    "mineral_deposit": "deposit_overlap_pct",
    "forest": "forest_pct",
    "soil_class_i_ii": "soil_class_i_ii_pct",
    "soil_class_iii": "soil_class_iii_pct",
}
# Constraint layers that only matter as "touches the site or not".
BOOL_CONSTRAINTS: dict[str, str] = {
    "heritage_register": "on_heritage_register",
    "landscape_park_or_ochk": "landscape_park_or_ochk",
    "gas_pipeline_zone": "gas_pipeline_zone",
    "airport_ols": "airport_ols",
}

# Industrial or brownfield areas must cover at least this share of the site: a site next to a plant is not it.
POWERED_BROWNFIELD_MIN_SHARE = 0.5
POWERED_BROWNFIELD_SUBSTATION_M = 100.0  # a 110 kV substation this close to that area makes it "powered"
# A plan zone must cover at least this share of the site to count: boundaries rarely align, so touching or
# centimetre slivers must not decide the zoning.
MIN_ZONING_OVERLAP_SHARE = 0.01
# OSM splits one physical line into many ways and maps busbars and portal spans inside a substation as short
# `power=line` ways. Joined ways shorter than this in total are such stubs, not a feed, so N-1 skips them.
MIN_PHYSICAL_LINE_M = 200.0
# An unnamed joined line shorter than this is station equipment (busbars, bay links up to about 400 m near
# Włocławek, Lubocza and Jaworzno), not a line that feeds a site.
MIN_UNNAMED_LINE_M = 500.0
# Second GPZ (backup feed): stations this close to the nearest GPZ are the same station mapped twice in OSM.
SAME_STATION_M = 300.0
SECOND_GPZ_START_M = 10_000.0  # first search radius; doubled until a second station is found
SECOND_GPZ_MAX_M = 1_000_000.0  # beyond this (the whole country) there is no second station


class GeomIndex:
    """Geometries with an STRtree, so per-site queries stay fast over a whole AOI."""

    def __init__(self, geoms: Iterable[BaseGeometry]) -> None:
        self.geoms: tuple[BaseGeometry, ...] = tuple(geoms)
        self._tree: STRtree | None = STRtree(self.geoms) if self.geoms else None

    def __len__(self) -> int:
        return len(self.geoms)

    def nearest_index(self, geom: BaseGeometry) -> int | None:
        """Position of the nearest geometry, or None for an empty index."""
        return None if self._tree is None else int(self._tree.nearest(geom))

    def nearest_distance_m(self, geom: BaseGeometry) -> float | None:
        """Distance to the nearest geometry in metres (0 when they touch), or None for an empty index."""
        if self._tree is None:
            return None
        return float(geom.distance(self.geoms[int(self._tree.nearest(geom))]))

    def indices_within_m(self, geom: BaseGeometry, radius_m: float) -> list[int]:
        """Positions of the geometries within `radius_m` metres of `geom`."""
        if self._tree is None:
            return []
        # Not `geom.buffer(radius_m)`: that polygon lies inside the true circle and loses hits near the limit.
        return [int(i) for i in self._tree.query(geom, predicate="dwithin", distance=radius_m)]

    def any_within_m(self, geoms: Sequence[BaseGeometry], radius_m: float) -> np.ndarray:
        """For each of `geoms`: is anything in the index within `radius_m` metres? One vectorised query."""
        near = np.zeros(len(geoms), dtype=bool)
        if self._tree is not None and len(geoms):
            (asked, _), distance = self._tree.query_nearest(
                np.asarray(geoms, dtype=object), return_distance=True, all_matches=False
            )
            near[asked[distance <= radius_m]] = True
        return near

    def within_m(self, geom: BaseGeometry, radius_m: float) -> list[BaseGeometry]:
        return [self.geoms[i] for i in self.indices_within_m(geom, radius_m)]

    def intersecting_indices(self, geom: BaseGeometry) -> list[int]:
        """Positions of the geometries that intersect `geom`, in ascending order."""
        if self._tree is None:
            return []
        return sorted(int(i) for i in self._tree.query(geom, predicate="intersects"))

    def intersecting(self, geom: BaseGeometry) -> list[BaseGeometry]:
        if self._tree is None:
            return []
        return [self.geoms[int(i)] for i in self._tree.query(geom, predicate="intersects")]


@dataclass(frozen=True)
class Layer:
    """Geometries from one source, with the provenance every derived value needs."""

    source_id: str
    index: GeomIndex
    as_of: datetime | None = None
    confidence: Confidence = Confidence.ESTIMATED
    # Optional per-geometry attributes, parallel to `index.geoms` (deposits keep name, mineral).
    attrs: tuple[Mapping[str, str], ...] = ()


@dataclass(frozen=True)
class Substation:
    osm_id: int
    cls: SubstationClass
    voltages: tuple[int, ...]
    geom: BaseGeometry  # Point, EPSG:2180
    name: str | None = None  # OSM `name` tag, used to match DSO capacity lists to GPZ
    operator: str | None = None  # OSM `operator` tag: tells a DSO/PSE station from an industrial one
    station_class: StationClass = (
        StationClass.UNKNOWN
    )  # whose station it is (model/grid.py `classify_station`)
    class_source: ClassSource | None = None  # what decided `station_class`; None for unknown
    class_confidence: Confidence = Confidence.MISSING


@dataclass(frozen=True)
class Line:
    osm_id: int
    voltage: int | None  # highest voltage in volts; None when the tag is missing
    geom: BaseGeometry  # LineString, EPSG:2180
    # Descriptive OSM tags for the map popup (PLAN R5). The N-1 count also reads `name` (`count_lines`).
    name: str | None = None
    ref: str | None = None
    operator: str | None = None
    circuits: int | None = None
    cables: int | None = None


@dataclass(frozen=True)
class GridIndex:
    """The OSM grid, indexed by the classes the scorer needs. Built once per run."""

    source_id: str
    as_of: datetime | None
    confidence: Confidence
    line110: _IdIndex
    line110_physical: _IdIndex  # 110 kV ways keyed by physical line (`physical_lines`), stubs left out
    line110_names: Mapping[
        int, frozenset[str]
    ]  # physical line id -> the named lines it carries, may be empty
    gpz110: _IdIndex  # GPZs that can be a connection point: operator_gpz and unknown (not generator/customer)
    gpz110_operator: _IdIndex  # operator_gpz only: full weight in the score
    gpz110_unknown: _IdIndex  # unknown class: reduced weight (`grid.unknown_station_weight`)
    other_stations: _IdIndex  # 110 kV/SN stations of a generator or customer: context, no points
    other_station_info: dict[int, tuple[StationClass, str | None]]  # osm_id → (class, name)
    hv110_substations: _IdIndex
    own_hv110: _IdIndex  # 110 kV substations of a plant owner (`is_plant_operator`)
    node: _IdIndex
    gpz_names: Mapping[int, str] = field(default_factory=dict)  # OSM id -> `name` of a GPZ that has one


@dataclass(frozen=True)
class ZoningLayer:
    """Planning zones from one source (KIMPZP, RU MPZP or RU plan ogólny), each mapped to a `ZoningKind`."""

    source_id: str
    as_of: datetime | None
    zones: tuple[tuple[ZoningKind, BaseGeometry], ...]
    confidence: Confidence = Confidence.VERIFIED


@dataclass(frozen=True)
class GpzCapacityItem:
    """One DSO GPZ with a matched location.

    `mw` is the published headroom, or None when nothing is published.
    """

    geom: BaseGeometry  # Point, EPSG:2180 (the matched OSM substation)
    source_id: str  # the DSO id, e.g. "enea"
    gpz_name: str
    mw: float | None
    as_of: datetime | None
    confidence: Confidence  # verified for a manual mapping, estimated for a fuzzy match
    osm_id: int | None = None  # the OSM station it was matched to, when that is clear
    # manual | name | location (the DSO's own coordinates) | location_and_name (they agree with OSM's name)
    match: str = "name"
    group: str | None = None  # the MW is shared by this group of stations


@dataclass(frozen=True)
class GpzCapacityLayer:
    """Published DSO capacity per matched GPZ (Phase 3). Only matched GPZs are in the layer."""

    items: tuple[GpzCapacityItem, ...]
    index: GeomIndex
    # OSM ids of every station the published values speak for (a station can be on the map twice).
    covered: frozenset[int] = frozenset()

    @classmethod
    def build(cls, items: Sequence[GpzCapacityItem], covered: Iterable[int] = ()) -> GpzCapacityLayer:
        return cls(tuple(items), GeomIndex(i.geom for i in items), frozenset(covered))


@dataclass(frozen=True)
class PointLayer:
    """Points from one PSE list (closed switchyards, ODB entries, planned load stations), EPSG:2180."""

    source_id: str
    as_of: datetime | None
    confidence: Confidence
    index: GeomIndex


@dataclass(frozen=True)
class PvFarmLayer:
    """Large solar plants from OSM (`osm_res.pv_farm_layer`): outline, name and MW, EPSG:2180."""

    source_id: str
    as_of: datetime | None
    confidence: Confidence
    index: GeomIndex
    names: tuple[str, ...]  # "" when the plant has no name in OSM
    mw: tuple[float, ...]  # tagged output, else estimated from the outline area


@dataclass(frozen=True)
class RouteLayers:
    """What the cable route proxy measures in a corridor (C5). A None index was not loaded: its numbers
    are missing.

    Polygons (`built_up`, `forest`, `protected`) give shares of the corridor, lines (`rail`, `motorway`,
    `river`) give crossings of the route. All EPSG:2180.
    """

    source_id: str
    as_of: datetime | None
    confidence: Confidence
    built_up: GeomIndex | None = None  # BDOT10k built-up land (PTZB)
    forest: GeomIndex | None = None  # BDOT10k forest (`rodzaj = las`)
    # The area the `built_up` and `forest` polygons cover (the powiat, from one BDOT10k zip). Their shares are
    # measured over the part of the corridor inside it; None: they cover the whole corridor.
    coverage: BaseGeometry | None = None
    protected: GeomIndex | None = None  # GDOŚ: Natura 2000, national parks, reserves
    rail: GeomIndex | None = None
    motorway: GeomIndex | None = None
    river: GeomIndex | None = None


class _IdIndex:
    """A GeomIndex whose items carry the OSM id, so distinct lines can be counted."""

    def __init__(self, items: Sequence[tuple[int, BaseGeometry]]) -> None:
        self.ids: tuple[int, ...] = tuple(i for i, _ in items)
        self.geoms = GeomIndex(g for _, g in items)

    def __len__(self) -> int:
        return len(self.geoms)

    def ids_within_m(self, geom: BaseGeometry, radius_m: float) -> set[int]:
        return {self.ids[i] for i in self.geoms.indices_within_m(geom, radius_m)}


def _node_key(xy: Sequence[float]) -> tuple[float, float]:
    """Ways that share an OSM node reproject to the same coordinates; rounding absorbs float noise."""
    return (round(xy[0], 2), round(xy[1], 2))


def physical_lines(ways: Sequence[tuple[int, BaseGeometry]]) -> list[int | None]:
    """For each way, the id of the physical line it belongs to, or None for a stub.

    Ways are joined where they meet end to end at a node that no other way touches (end or vertex), so a line
    split into many ways counts once while a branch point or a substation's busbar keeps lines apart. A line's
    id is its smallest way id. A joined line shorter than `MIN_PHYSICAL_LINE_M` is a stub (None).
    Non-LineString geometries are left as lines of their own.
    """
    parent = list(range(len(ways)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    degree: Counter[tuple[float, float]] = Counter()
    ends: dict[tuple[float, float], list[int]] = {}
    for i, (_, geom) in enumerate(ways):
        if geom.geom_type != "LineString":
            continue
        coords = list(geom.coords)
        degree.update(_node_key(xy) for xy in coords)
        for xy in (coords[0], coords[-1]):
            ends.setdefault(_node_key(xy), []).append(i)
    for key, at in ends.items():
        if degree[key] == 2 and len(at) == 2 and at[0] != at[1]:
            parent[root(at[0])] = root(at[1])

    length: dict[int, float] = {}
    line_id: dict[int, int] = {}
    for i, (osm_id, geom) in enumerate(ways):
        r = root(i)
        length[r] = length.get(r, 0.0) + geom.length
        line_id[r] = min(line_id.get(r, osm_id), osm_id)
    return [line_id[root(i)] if length[root(i)] >= MIN_PHYSICAL_LINE_M else None for i in range(len(ways))]


_NAME_SPLIT = re.compile(r"[,;+]")
_NAME_NOISE = re.compile(r"\bodg\b.*|\b(?:\d+\s*x\s*)?\d+\s*kv\b|\b\d+\s*x\s", re.IGNORECASE)


def line_names(name: str | None) -> frozenset[str]:
    """The lines an OSM way carries, from its `name`: "Dobrzeń–Ozimek I, Dobrzeń–Ozimek II" is two.

    Voltage and a branch ("odg. ...") are dropped and the ends sorted, so "A–B", "110kV B - A" and
    "A–B odg. C" match.
    """
    out = set()
    for part in _NAME_SPLIT.split(name or ""):
        ends = [e.strip(" .") for e in re.split(r"[-–—]", _NAME_NOISE.sub("", part).lower())]
        if key := "-".join(sorted(e for e in ends if e)):
            out.add(key)
    return frozenset(out)


def count_lines(near: Iterable[int], names: Mapping[int, frozenset[str]]) -> int:
    """How many distinct lines the physical lines `near` are.

    One line is often several physical lines, cut where a second one joins or leaves its towers. So named
    lines are counted, not pieces. Lines on exactly the same pieces share all their towers here and count
    once, and a line whose pieces are all shared with a line that has more of them adds nothing. A
    piece without a name counts as a line of its own. Never more than the pieces.
    """
    pieces = set(near)
    on: dict[str, set[int]] = {}
    unnamed = 0
    for p in pieces:
        unnamed += not names[p]
        for name in names[p]:
            on.setdefault(name, set()).add(p)
    routes = {frozenset(s) for s in on.values()}
    distinct = sum(not any(r < other for other in routes) for r in routes)
    return min(distinct + unnamed, len(pieces))


_COUNTED = frozenset({StationClass.OPERATOR_GPZ, StationClass.UNKNOWN})


def build_grid_index(
    substations: Iterable[Substation],
    lines: Iterable[Line],
    *,
    source_id: str = "osm_power",
    as_of: datetime | None = None,
    confidence: Confidence = Confidence.ESTIMATED,
) -> GridIndex:
    subs = list(substations)
    lines110 = [ln for ln in lines if ln.voltage is not None and V_110 <= ln.voltage < V_220]
    ways110 = [(ln.osm_id, ln.geom) for ln in lines110]
    line_ids = physical_lines(ways110)
    names: dict[int, frozenset[str]] = {}
    length: Counter[int] = Counter()
    for pid, ln in zip(line_ids, lines110, strict=True):
        if pid is not None:
            names[pid] = names.get(pid, frozenset()) | line_names(ln.name)
            length[pid] += ln.geom.length
    names = {pid: n for pid, n in names.items() if n or length[pid] >= MIN_UNNAMED_LINE_M}
    gpz = [s for s in subs if s.cls is SubstationClass.GPZ_110_SN]
    return GridIndex(
        source_id=source_id,
        as_of=as_of,
        confidence=confidence,
        line110=_IdIndex(ways110),
        line110_physical=_IdIndex(
            [(pid, geom) for pid, (_, geom) in zip(line_ids, ways110, strict=True) if pid in names]
        ),
        line110_names=names,
        gpz110=_IdIndex([(s.osm_id, s.geom) for s in gpz if s.station_class in _COUNTED]),
        gpz110_operator=_IdIndex(
            [(s.osm_id, s.geom) for s in gpz if s.station_class is StationClass.OPERATOR_GPZ]
        ),
        gpz110_unknown=_IdIndex([(s.osm_id, s.geom) for s in gpz if s.station_class is StationClass.UNKNOWN]),
        other_stations=_IdIndex([(s.osm_id, s.geom) for s in gpz if s.station_class not in _COUNTED]),
        other_station_info={
            s.osm_id: (s.station_class, s.name) for s in gpz if s.station_class not in _COUNTED
        },
        hv110_substations=_IdIndex(
            [(s.osm_id, s.geom) for s in subs if any(V_110 <= v < V_220 for v in s.voltages)]
        ),
        own_hv110=_IdIndex(
            [
                (s.osm_id, s.geom)
                for s in subs
                if any(V_110 <= v < V_220 for v in s.voltages) and is_plant_operator(s.operator)
            ]
        ),
        node=_IdIndex([(s.osm_id, s.geom) for s in subs if s.cls is SubstationClass.NODE_220_400]),
        gpz_names={s.osm_id: s.name for s in gpz if s.name},
    )


def _fact[T](value: T, source_id: str, as_of: datetime | None, confidence: Confidence) -> Fact[T] | None:
    """A fact, or None (missing) when a geometry gave a non-finite number.

    NaN would score as a real value (every comparison with it is False) and cannot be stored as JSON.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return Fact(value=value, source_id=source_id, as_of=as_of, confidence=confidence)


def passes_grid_prefilter(geom: BaseGeometry, grid: GridIndex, prefilter: Prefilter) -> bool:
    """Brief step 4: keep a zone if a 110 kV line, a GPZ or a 220/400 kV node is near enough (any one)."""
    checks = (
        (grid.line110.geoms, prefilter.line110_km),
        (grid.gpz110.geoms, prefilter.gpz110_km),
        (grid.node.geoms, prefilter.node_220_400_km),
    )
    for index, limit_km in checks:
        distance = index.nearest_distance_m(geom)
        if distance is not None and distance <= limit_km * M_PER_KM:
            return True
    return False


def other_station_facts(site: BaseGeometry, grid: GridIndex) -> dict[str, Fact[Any] | None]:
    """The nearest generator/customer 110 kV station: its distance, class and name (context, never points)."""
    index = grid.other_stations.geoms
    position = index.nearest_index(site)
    if position is None:
        return {"dist_other_station_km": None, "other_station_class": None, "other_station_name": None}
    distance = site.distance(index.geoms[position])
    station_class, name = grid.other_station_info[grid.other_stations.ids[position]]
    src, as_of, conf = grid.source_id, grid.as_of, grid.confidence
    return {
        "dist_other_station_km": _fact(distance / M_PER_KM, src, as_of, conf),
        "other_station_class": _fact(station_class.value, src, as_of, conf),
        "other_station_name": _fact(name or "", src, as_of, conf),
    }


def second_gpz_km_fact(site: BaseGeometry, grid: GridIndex) -> Fact[float] | None:
    """Distance in km to the second-nearest operator GPZ: the backup feed from another station (B2).

    A station closer than `SAME_STATION_M` to the nearest one is the same station mapped twice in OSM, so it
    is skipped. Missing when fewer than two distinct operator GPZs are loaded. Informational: not scored.
    """
    index = grid.gpz110_operator.geoms
    first = index.nearest_index(site)
    if first is None:
        return None
    first_geom = index.geoms[first]
    radius = max(2 * site.distance(first_geom), SECOND_GPZ_START_M)
    while True:
        distances = [
            site.distance(index.geoms[i])
            for i in index.indices_within_m(site, radius)
            if index.geoms[i].distance(first_geom) > SAME_STATION_M
        ]
        if distances:
            return _fact(min(distances) / M_PER_KM, grid.source_id, grid.as_of, Confidence.ESTIMATED)
        if radius >= SECOND_GPZ_MAX_M:
            return None
        radius *= 2


def independent_lines_fact(site: BaseGeometry, grid: GridIndex, cfg: ScoringConfig) -> Fact[int] | None:
    """The N-1 count: distinct 110 kV lines (`count_lines`) within the N-1 radius. Missing without them."""
    if not len(grid.line110):
        return None
    radius = cfg.grid.two_independent_110_lines_within_km * M_PER_KM
    n = count_lines(grid.line110_physical.ids_within_m(site, radius), grid.line110_names)
    return _fact(n, grid.source_id, grid.as_of, grid.confidence)


def grid_facts(
    site: BaseGeometry, grid: GridIndex, cfg: ScoringConfig
) -> dict[str, Fact[float] | Fact[int] | None]:
    """Distances to the nearest 110 kV line, GPZ and 220/400 kV node, and the N-1 count of physical lines."""
    src, as_of, conf = grid.source_id, grid.as_of, grid.confidence

    def km(index: _IdIndex) -> Fact[float] | None:
        distance = index.geoms.nearest_distance_m(site)
        return None if distance is None else _fact(distance / M_PER_KM, src, as_of, conf)

    return {
        "dist_line110_km": km(grid.line110),
        "dist_gpz110_km": km(grid.gpz110),
        "dist_gpz110_operator_km": km(grid.gpz110_operator),
        "dist_gpz110_unknown_km": km(grid.gpz110_unknown),
        "dist_second_gpz_km": second_gpz_km_fact(site, grid),
        **other_station_facts(site, grid),
        "dist_node_220_400_km": km(grid.node),
        "independent_110_lines_near": independent_lines_fact(site, grid, cfg),
    }


def powered_brownfield(site: BaseGeometry, industrial: Layer | None, grid: GridIndex) -> Fact[bool] | None:
    """Brief section 3: a site that lies on an industrial or brownfield area with its own 110 kV substation.

    The areas must cover at least `POWERED_BROWNFIELD_MIN_SHARE` of the site, so housing or fields beside a
    plant do not count. "Own" means a plant owner's station (`is_plant_operator`): not a DSO or PSE, not rail
    traction, not a utility such as waterworks or a pipeline, and not a station with no operator tag.
    OSM does not tell a working plant from a closed one, so True means "industrial with own station".
    Missing (None) when either the industrial layer or the grid is not loaded; False when both are loaded and
    the site is not such an area.
    """
    if industrial is None or not len(grid.hv110_substations):
        return None
    no = _fact(False, grid.source_id, grid.as_of, grid.confidence)
    areas = industrial.index.intersecting(site)
    if not areas or site.area == 0:
        return no
    if unary_union(areas).intersection(site).area < POWERED_BROWNFIELD_MIN_SHARE * site.area:
        return no
    for area in areas:
        if grid.own_hv110.geoms.within_m(area, POWERED_BROWNFIELD_SUBSTATION_M):
            return _fact(True, grid.source_id, grid.as_of, grid.confidence)
    return no


def zoning_fact(
    site: BaseGeometry, zoning: Sequence[ZoningLayer], industrial: Layer | None
) -> Fact[ZoningKind] | None:
    """The zone covering most of the site in the first layer that has one; else an industrial area as
    `unknown`; else `unknown`, missing.

    `zoning` is in order of precedence (an MPZP in force before a procedure, both before the plan ogólny).
    Returns None only when no planning layer is loaded at all. A loaded register without a plan is
    "unknown", not "bad" (brief 3, R3), so it is never counted as a known plan.
    """
    for layer in zoning:
        best: tuple[float, ZoningKind] | None = None
        for kind, zone in layer.zones:
            if not zone.intersects(site):
                continue
            overlap = zone.intersection(site).area
            if overlap < site.area * MIN_ZONING_OVERLAP_SHARE:
                continue
            if best is None or overlap > best[0]:
                best = (overlap, kind)
        if best is not None:
            return _fact(best[1], layer.source_id, layer.as_of, layer.confidence)
    if industrial is not None and industrial.index.intersecting(site):
        return _fact(ZoningKind.UNKNOWN, industrial.source_id, industrial.as_of, Confidence.ESTIMATED)
    if zoning:
        return _fact(ZoningKind.UNKNOWN, zoning[0].source_id, zoning[0].as_of, Confidence.MISSING)
    return None


def overlap_pct(site: BaseGeometry, geoms: Sequence[BaseGeometry]) -> float:
    """Share of the site's area (0–100) covered by the given geometries."""
    hits = [g for g in geoms if g.intersects(site)]
    if not hits or site.area == 0:
        return 0.0
    covered = unary_union(hits).intersection(site).area
    return float(min(100.0, 100.0 * covered / site.area))


def deposit_list(site: BaseGeometry, layer: Layer) -> list[dict[str, str]]:
    """The distinct deposits (name, mineral, status) under the site; one deposit has several contours.

    `status` is the development status (P, R, E, Z) when the layer carries it; the MIDAS layer does not,
    so it is usually empty.
    """
    seen: dict[tuple[str, str, str], dict[str, str]] = {}
    for i in layer.index.intersecting_indices(site):
        attrs = layer.attrs[i] if i < len(layer.attrs) else {}
        entry = {
            "name": attrs.get("name", ""),
            "mineral": attrs.get("mineral", ""),
            "status": attrs.get("status", ""),
        }
        seen.setdefault((entry["name"], entry["mineral"], entry["status"]), entry)
    return list(seen.values())


def constraint_facts(
    site: BaseGeometry, constraints: Mapping[str, Layer]
) -> dict[str, Fact[float] | Fact[bool] | Fact[list[dict[str, str]]] | None]:
    """Percent-overlap and touch facts for each constraint layer that is loaded (SiteFeatures fields)."""
    out: dict[str, Fact[float] | Fact[bool] | Fact[list[dict[str, str]]] | None] = {}
    for name, field_name in PCT_CONSTRAINTS.items():
        layer = constraints.get(name)
        if layer is None:
            continue
        pct = overlap_pct(site, layer.index.intersecting(site))
        out[field_name] = _fact(pct, layer.source_id, layer.as_of, layer.confidence)
        if name == "mineral_deposit":
            out["deposit_list"] = _fact(
                deposit_list(site, layer), layer.source_id, layer.as_of, layer.confidence
            )
    for name, field_name in BOOL_CONSTRAINTS.items():
        layer = constraints.get(name)
        if layer is None:
            continue
        out[field_name] = _fact(
            bool(layer.index.intersecting(site)), layer.source_id, layer.as_of, layer.confidence
        )
    return out


def heat_network_km_fact(site: BaseGeometry, heat: Layer | None) -> Fact[float] | None:
    """Distance in km to the nearest town with a heat concession (its urban gmina), 0 inside it.

    Missing when the concession list is not loaded or no concession town could be placed on the map.
    """
    if heat is None:
        return None
    distance = heat.index.nearest_distance_m(site)
    return (
        None if distance is None else _fact(distance / M_PER_KM, heat.source_id, heat.as_of, heat.confidence)
    )


def telecom_node_km_fact(site: BaseGeometry, telecom: Layer | None) -> Fact[float] | None:
    """Distance in km to the nearest SIIS node with a fibre interface (UKE archive), 0 for a node on the site.

    Missing when the node layer is not loaded. An estimate of fibre access, not of capacity.
    """
    if telecom is None:
        return None
    distance = telecom.index.nearest_distance_m(site)
    return (
        None
        if distance is None
        else _fact(distance / M_PER_KM, telecom.source_id, telecom.as_of, telecom.confidence)
    )


def big_city_km_fact(site: BaseGeometry, cities: Layer | None) -> Fact[float] | None:
    """Distance in km to the nearest big city (its PRG urban gmina), 0 inside it.

    Missing when the city layer is not loaded or none of the configured cities could be placed.
    """
    if cities is None:
        return None
    distance = cities.index.nearest_distance_m(site)
    return (
        None
        if distance is None
        else _fact(distance / M_PER_KM, cities.source_id, cities.as_of, cities.confidence)
    )


def airport_facts(site: BaseGeometry, airports: Layer | None) -> dict[str, Fact[Any] | None]:
    """The nearest passenger airport (`sources/airports.py`): straight-line km and its label.

    Missing when the airport list is not configured. Information only, never points.
    """
    position = None if airports is None else airports.index.nearest_index(site)
    if airports is None or position is None:
        return {"dist_airport_km": None, "airport_name": None}
    distance = site.distance(airports.index.geoms[position])
    src, as_of, conf = airports.source_id, airports.as_of, airports.confidence
    return {
        "dist_airport_km": _fact(distance / M_PER_KM, src, as_of, conf),
        "airport_name": _fact(airports.attrs[position]["label"], src, as_of, conf),
    }


def rail_line_km_fact(site: BaseGeometry, rail: Layer | None) -> Fact[float] | None:
    """Distance in km to the nearest railway line in use (`sources/osm_rail.py`), 0 when one crosses the site.

    Context only (TAK question 1.24): no points. Missing when the rail layer is not loaded.
    """
    if rail is None:
        return None
    distance = rail.index.nearest_distance_m(site)
    return (
        None if distance is None else _fact(distance / M_PER_KM, rail.source_id, rail.as_of, rail.confidence)
    )


def res_cluster_km_fact(site: BaseGeometry, res: Layer | None) -> Fact[float] | None:
    """Distance in km to the nearest wind or solar cluster (`sources/osm_res.py`), 0 when one touches it.

    Missing when the layer is not loaded or has no cluster.
    """
    if res is None:
        return None
    distance = res.index.nearest_distance_m(site)
    return None if distance is None else _fact(distance / M_PER_KM, res.source_id, res.as_of, res.confidence)


def pv_farm_facts(site: BaseGeometry, farms: PvFarmLayer | None) -> dict[str, Fact[Any] | None]:
    """The nearest large PV farm (B5.1): its distance in km (0 when it touches the site), name and MW.

    Informational, never points: a station with many generation connections welcomes a large load, but PV is
    no power source for a data centre on its own. Missing when the layer is not loaded or has no farm.
    """
    position = None if farms is None else farms.index.nearest_index(site)
    if farms is None or position is None:
        return {"dist_pv_farm_50mw_km": None, "pv_farm_50mw_name": None, "pv_farm_50mw_mw": None}
    distance = site.distance(farms.index.geoms[position])
    src, as_of, conf = farms.source_id, farms.as_of, farms.confidence
    return {
        "dist_pv_farm_50mw_km": _fact(distance / M_PER_KM, src, as_of, conf),
        "pv_farm_50mw_name": _fact(farms.names[position], src, as_of, conf),
        "pv_farm_50mw_mw": _fact(farms.mw[position], src, as_of, conf),
    }


ROUTE_CROSSING_MERGE_M = (
    100.0  # crossings this close along the route are one (dual carriageways, a river's arms)
)
ROUTE_SITE_TOUCH_M = 1.0  # a target this close to the site needs no cable route


def _route_crossings(line: BaseGeometry, index: GeomIndex | None) -> int | None:
    """Times the route crosses the lines of `index`, nearby crossings counted once. None: not loaded."""
    if index is None:
        return None
    positions: list[float] = []
    for geom in index.intersecting(line):
        for part in shapely.get_parts(line.intersection(geom)):
            if part.is_empty:
                continue
            # A line running along the route (not across it) counts once, at its middle.
            point = part if part.geom_type == "Point" else part.interpolate(0.5, normalized=True)
            positions.append(float(line.project(point)))
    positions.sort()
    return sum(
        1 for i, at in enumerate(positions) if i == 0 or at - positions[i - 1] > ROUTE_CROSSING_MERGE_M
    )


def _route_share_pct(corridor: BaseGeometry, index: GeomIndex | None) -> float | None:
    """Share (0-100) of the corridor's area covered by the polygons of `index`. None: not loaded."""
    if index is None or corridor.area == 0:
        return None
    hits = index.intersecting(corridor)
    if not hits:
        return 0.0
    clipped = shapely.intersection(np.asarray(hits, dtype=object), corridor)  # clip first: forests are huge
    return float(min(100.0, 100.0 * unary_union(clipped).area / corridor.area))


def _round(value: float | int | None, digits: int) -> float | int | None:
    return None if value is None else round(value, digits)


def _route_entry(
    site: BaseGeometry,
    target: BaseGeometry,
    target_id: int,
    name: str | None,
    layers: RouteLayers,
    cfg: Route,
) -> dict[str, Any]:
    """One route: the straight line between the site's edge and the target, with the corridor numbers."""
    line = shapely.shortest_line(site, target)
    metres = float(line.length)
    entry: dict[str, Any] = {
        "osm_id": target_id,
        "name": name,
        "km": round(metres / M_PER_KM, 2),
        "measured": False,
        "covered_pct": None,
        "built_up_pct": None,
        "protected_pct": None,
        "forest_pct": None,
        "rail": None,
        "motorway": None,
        "river": None,
    }
    if metres > cfg.max_km * M_PER_KM:
        return entry
    entry["measured"] = True
    if metres < ROUTE_SITE_TOUCH_M:  # the target is at the site: no route to build
        entry["covered_pct"] = 100.0
        for key in ("built_up_pct", "protected_pct", "forest_pct"):
            entry[key] = 0.0 if getattr(layers, _SHARE_LAYERS[key]) is not None else None
        for key in ("rail", "motorway", "river"):
            entry[key] = 0 if getattr(layers, key) is not None else None
        return entry
    corridor = line.buffer(cfg.corridor_m / 2, cap_style="flat")
    # BDOT10k covers the powiat only: built-up land and forest are measured over the part of the corridor
    # that lies in it.
    inside = corridor if layers.coverage is None else corridor.intersection(layers.coverage)
    entry["covered_pct"] = round(min(100.0, 100.0 * inside.area / corridor.area), 1)
    for key, layer in _SHARE_LAYERS.items():
        measured_in = inside if layer in _COVERED_LAYERS else corridor
        entry[key] = _round(_route_share_pct(measured_in, getattr(layers, layer)), 1)
    for key in ("rail", "motorway", "river"):
        entry[key] = _route_crossings(line, getattr(layers, key))
    return entry


_SHARE_LAYERS = {"built_up_pct": "built_up", "protected_pct": "protected", "forest_pct": "forest"}
_COVERED_LAYERS = ("built_up", "forest")  # the layers that cover the powiat only (`RouteLayers.coverage`)


def route_corridor_fact(
    site: BaseGeometry, layers: RouteLayers | None, grid: GridIndex | None, cfg: Route
) -> Fact[dict[str, Any]] | None:
    """Cable route difficulty proxy (C5): a straight line to the nearest operator GPZ and PSE node.

    The value is `{"corridor_m": w, "gpz": entry | None, "node": entry | None}`. An entry has the OSM id, the
    name (GPZ only), the line's length in km, `measured` (false for a route longer than `cfg.max_km`: length
    only) and, in a corridor `cfg.corridor_m` wide, the shares (%) of built-up land, protected areas and
    forest and the crossings of rail, motorways and rivers. A number the layers cannot give is None.
    Informational, never points: the real route follows roads and plots. Missing when the layers or the
    grid are not loaded, or no target exists.
    """
    if layers is None or grid is None:
        return None
    entries: dict[str, dict[str, Any] | None] = {}
    for key, ids in (("gpz", grid.gpz110_operator), ("node", grid.node)):
        position = ids.geoms.nearest_index(site)
        entries[key] = (
            None
            if position is None
            else _route_entry(
                site,
                ids.geoms.geoms[position],
                ids.ids[position],
                grid.gpz_names.get(ids.ids[position]) if key == "gpz" else None,
                layers,
                cfg,
            )
        )
    if entries["gpz"] is None and entries["node"] is None:
        return None
    value = {"corridor_m": cfg.corridor_m, **entries}
    return _fact(value, layers.source_id, layers.as_of, layers.confidence)


def residential_fact(site: BaseGeometry, residential: Layer | None) -> Fact[float] | None:
    """Distance to the nearest residential building, in metres."""
    if residential is None:
        return None
    distance = residential.index.nearest_distance_m(site)
    if distance is None:
        return None
    return _fact(distance, residential.source_id, residential.as_of, residential.confidence)


def public_road_fact(site: BaseGeometry, roads: Layer | None) -> Fact[float] | None:
    """Distance to the nearest public road, in metres (0 when the site touches one)."""
    if roads is None:
        return None
    distance = roads.index.nearest_distance_m(site)
    if distance is None:
        return None
    return _fact(distance, roads.source_id, roads.as_of, roads.confidence)


def residential_clear_fact(
    site: BaseGeometry, residential: Layer | None, threshold_m: float
) -> Fact[float] | None:
    """Hectares of the largest connected part of the site at least `threshold_m` from housing (BDOT10k).

    Buildings inside the site count too (a farmhouse on the plot is someone's home). Edge distance alone
    would exclude a 70 ha site for one house 2 m past its fence, so the hard filter asks whether the campus
    still fits.
    """
    if residential is None:
        return None
    near = residential.index.within_m(site, threshold_m)
    clear = site.difference(unary_union([g.buffer(threshold_m) for g in near])) if near else site
    parts = getattr(clear, "geoms", [clear])
    largest_ha = max((p.area for p in parts), default=0.0) / 10_000
    return _fact(largest_ha, residential.source_id, residential.as_of, residential.confidence)


# A new hall keeps this far from a building that stays (fire separation, a yard and a road around it).
BUILDING_CLEARANCE_M = 20.0


def built_up_facts(site: BaseGeometry, buildings: Layer | None) -> dict[str, Fact[float] | None]:
    """How much of the site existing buildings already take (BDOT10k, every function, ruins left out).

    `built_up_pct`: share of the site under building footprints (0-100). `built_free_ha`: hectares of the
    largest connected part of the site at least `BUILDING_CLEARANCE_M` from every building, i.e. land a new
    campus could use without demolishing anything. Yards, car parks and roads are not buildings, so a working
    logistics park reads freer than it is: the profiles treat any real share as a reason to look at the photo.
    """
    if buildings is None:
        return {"built_up_pct": None, "built_free_ha": None}
    near = buildings.index.within_m(site, BUILDING_CLEARANCE_M)
    pct = overlap_pct(site, near)
    clear = site.difference(unary_union([g.buffer(BUILDING_CLEARANCE_M) for g in near])) if near else site
    parts = getattr(clear, "geoms", [clear])
    free_ha = max((p.area for p in parts), default=0.0) / 10_000
    src, as_of, conf = buildings.source_id, buildings.as_of, buildings.confidence
    return {"built_up_pct": _fact(pct, src, as_of, conf), "built_free_ha": _fact(free_ha, src, as_of, conf)}


def published_headroom_fact(
    site: BaseGeometry, layer: GpzCapacityLayer, cfg: ScoringConfig
) -> Fact[float] | None:
    """Published MW of the nearest GPZ (within `published_gpz_km`) that has a published value.

    Missing (None) when no such GPZ exists. A GPZ with a published 0 MW is a real zero, not missing.
    """
    nearest = nearest_published_gpz(site, layer, cfg)
    if nearest is None or nearest.mw is None:
        return None
    return _fact(nearest.mw, nearest.source_id, nearest.as_of, nearest.confidence)


def nearest_published_gpz(
    site: BaseGeometry, layer: GpzCapacityLayer, cfg: ScoringConfig
) -> GpzCapacityItem | None:
    """The nearest GPZ with a published value, even if another GPZ is nearer (owner's decision 29.12.2026).

    Two stations at the same distance: the one with less MW, then by name, so the answer never depends on
    the order of the rows.
    """
    radius = cfg.grid.published_gpz_km * M_PER_KM
    candidates = [
        layer.items[i] for i in layer.index.indices_within_m(site, radius) if layer.items[i].mw is not None
    ]
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda i: (round(site.distance(i.geom), 3), i.mw or 0.0, i.source_id, i.gpz_name),
    )


NEARER_GPZ_MIN_M = 100.0


def published_gpz_fact(
    site: BaseGeometry, layer: GpzCapacityLayer, grid: GridIndex | None, cfg: ScoringConfig
) -> Fact[dict[str, Any]] | None:
    """Which station `published_headroom_fact` reads, and the nearer GPZ that has no published value.

    `nearer` is the nearest station that could be a connection point (`grid.gpz110`), lies closer than the
    published one (by `NEARER_GPZ_MIN_M` or more, since coordinates are not exact) and is not covered by any
    published value; None when there is none or no grid is loaded.
    """
    item = nearest_published_gpz(site, layer, cfg)
    if item is None:
        return None
    distance = site.distance(item.geom)
    detail: dict[str, Any] = {
        "name": item.gpz_name,
        "label": station_label(item.gpz_name) or item.gpz_name,
        "km": round(distance / M_PER_KM, 3),
        "osm_id": item.osm_id,
        "match": item.match,
        "group": item.group,
        "nearer": None,
    }
    if grid is not None:
        ids, geoms = grid.gpz110.ids, grid.gpz110.geoms
        closer = [
            (d, ids[i])
            for i in geoms.indices_within_m(site, distance)
            if ids[i] not in layer.covered
            and distance - (d := site.distance(geoms.geoms[i])) >= NEARER_GPZ_MIN_M
        ]
        if closer:
            d, osm_id = min(closer)
            detail["nearer"] = {
                "label": station_label(grid.gpz_names.get(osm_id)),
                "km": round(d / M_PER_KM, 3),
                "osm_id": osm_id,
                "source_id": grid.source_id,
                "as_of": grid.as_of.isoformat() if grid.as_of else None,
            }
    return _fact(detail, item.source_id, item.as_of, item.confidence)


def closed_switchyard_fact(
    site: BaseGeometry, layer: PointLayer | None, cfg: ScoringConfig
) -> Fact[bool] | None:
    """True when a closed PSE switchyard is within `closed_switchyard_km`.

    Missing when the list is not loaded.
    """
    if layer is None:
        return None
    hit = bool(layer.index.indices_within_m(site, cfg.grid.closed_switchyard_km * M_PER_KM))
    return _fact(hit, layer.source_id, layer.as_of, layer.confidence)


def nearest_point_km_fact(site: BaseGeometry, layer: PointLayer | None) -> Fact[float] | None:
    """Distance in km to the nearest point of a PSE list. Missing when the list is not loaded or empty."""
    if layer is None:
        return None
    distance = layer.index.nearest_distance_m(site)
    return (
        None
        if distance is None
        else _fact(distance / M_PER_KM, layer.source_id, layer.as_of, layer.confidence)
    )


@dataclass(frozen=True)
class NatureDistanceLayer:
    """GDOŚ areas by `SiteFeatures` distance field, and Poland's border, where the GDOŚ data stops."""

    indexes: Mapping[str, GeomIndex]  # e.g. "dist_natura2000_km" -> Natura 2000 areas
    border: GeomIndex  # pieces of the PRG country outline (the territorial sea included)
    source_id: str
    as_of: datetime | None = None
    confidence: Confidence = Confidence.ESTIMATED


def nature_distance_facts(
    site: BaseGeometry, nature: NatureDistanceLayer | None
) -> dict[str, Fact[float] | None]:
    """Distance in km to the nearest area of each kind, 0 when the site touches one (TAK question 4.4).

    The GDOŚ layers cover Poland only. When the nearest Polish area is farther than the border, an area abroad
    may be nearer, so the distance is missing rather than a wrong "far". Informational: never scored.
    """
    if nature is None:
        return {}
    border_m = nature.border.nearest_distance_m(site)
    out: dict[str, Fact[float] | None] = {}
    for name, index in nature.indexes.items():
        distance = index.nearest_distance_m(site)
        if distance is None or (border_m is not None and distance > border_m):
            out[name] = None
        else:
            out[name] = _fact(distance / M_PER_KM, nature.source_id, nature.as_of, nature.confidence)
    return out


@dataclass(frozen=True)
class SiteLayers:
    """Everything a site's features come from. A None layer means "not loaded", so its facts are missing."""

    grid: GridIndex | None = None
    zoning: tuple[ZoningLayer, ...] = ()  # in order of precedence, see `zoning_fact`
    plan_ogolny: PlanOgolnyLayer | None = None  # OUZ, plan acts and zone parameters (RU)
    plan_register: PlanRegister | None = None  # gminas with a plan ogólny in force (RU act list)
    industrial: Layer | None = None  # OSM / BDOT10k industrial and brownfield areas
    residential: Layer | None = None  # residential buildings
    buildings: Layer | None = None  # every building, any function (BDOT10k)
    roads: Layer | None = None  # public roads (BDOT10k lines)
    constraints: dict[str, Layer] = field(default_factory=dict)
    capacity: GpzCapacityLayer | None = None  # DSO published capacity per matched GPZ
    pse_closed: PointLayer | None = None  # PSE closed switchyards (no connection possible)
    pse_odb: PointLayer | None = None  # PSE connection conditions issued (demand signal)
    pse_planned: PointLayer | None = None  # PSE planned load stations
    heat: Layer | None = None  # towns with a heat concession (URE), placed by their urban gmina
    telecom: Layer | None = None  # SIIS nodes with a fibre interface (UKE archive, data as of 31.12.2021)
    psi: PsiLayer | None = None  # regional aid rates by gmina (PSI map, regulation 2021 poz. 2422)
    big_cities: Layer | None = None  # `connectivity.cities`, placed by their PRG urban gmina
    airports: Layer | None = None  # `connectivity.airports`: passenger airports, labelled "Katowice (KTW)"
    res_clusters: Layer | None = None  # wind and solar clusters from OSM (`sources/osm_res.py`)
    pv_farms: PvFarmLayer | None = None  # solar plants of 50 MW or more from OSM (`sources/osm_res.py`)
    osd_private: OsdLayer | None = None  # private distribution operators by gmina (`sources/ure_osd.py`)
    nature: NatureDistanceLayer | None = None  # GDOŚ areas for the nearest-area distances (TAK 4.4)
    route: RouteLayers | None = None  # corridor of the cable route proxy (C5)
    rail: Layer | None = None  # railway lines in use from OSM (`sources/osm_rail.py`)
    # Estimated class III soil share per site_id, sampled from KIUG for the sites the hard filters keep.
    soil_iii: dict[str, Fact[float]] = field(default_factory=dict)
    # Hectares of neighbouring EGiB parcels per site_id (`sites.expansion_ha`), from the fetched parcels.
    expansion_ha: dict[str, Fact[float]] = field(default_factory=dict)


def build_site_features(
    site: Site,
    layers: SiteLayers,
    cfg: ScoringConfig,
    *,
    parcels_source_id: str = "egib",
    parcels_as_of: datetime | None = None,
) -> SiteFeatures:
    """Compute every feature the scorer knows how to use from one candidate site and the loaded layers."""
    features: dict[str, Any] = {
        "area_ha": _fact(site.area_ha, parcels_source_id, parcels_as_of, Confidence.VERIFIED),
        "compactness": _fact(site.compactness, parcels_source_id, parcels_as_of, Confidence.VERIFIED),
        "parcel_count": _fact(len(site.parcel_ids), parcels_source_id, parcels_as_of, Confidence.VERIFIED),
    }
    if layers.grid is not None:
        features.update(grid_facts(site.geom, layers.grid, cfg))
        features["powered_brownfield"] = powered_brownfield(site.geom, layers.industrial, layers.grid)
    if layers.capacity is not None:
        features["published_gpz_headroom_mw"] = published_headroom_fact(site.geom, layers.capacity, cfg)
        features["published_gpz"] = published_gpz_fact(site.geom, layers.capacity, layers.grid, cfg)
    features["closed_switchyard_nearby"] = closed_switchyard_fact(site.geom, layers.pse_closed, cfg)
    features["dist_pse_odb_km"] = nearest_point_km_fact(site.geom, layers.pse_odb)
    features["dist_pse_planned_station_km"] = nearest_point_km_fact(site.geom, layers.pse_planned)
    features["dist_heat_network_km"] = heat_network_km_fact(site.geom, layers.heat)
    features["dist_telecom_node_km"] = telecom_node_km_fact(site.geom, layers.telecom)
    features["psi_aid_pts"] = psi_points_fact(site.geom, layers.psi, cfg)
    features["dist_big_city_km"] = big_city_km_fact(site.geom, layers.big_cities)
    features.update(airport_facts(site.geom, layers.airports))
    features["dist_res_cluster_km"] = res_cluster_km_fact(site.geom, layers.res_clusters)
    features.update(pv_farm_facts(site.geom, layers.pv_farms))
    features.update(osd_private_facts(site.geom, layers.osd_private))
    features["dist_rail_km"] = rail_line_km_fact(site.geom, layers.rail)
    features["route_corridor"] = route_corridor_fact(site.geom, layers.route, layers.grid, cfg.route)
    features["zoning"] = zoning_fact(site.geom, layers.zoning, layers.industrial)
    features.update(
        planning_facts(
            site.geom,
            layers.plan_ogolny,
            mpzp_from_kimpzp=features["zoning"] is not None and features["zoning"].source_id == "kimpzp",
        )
    )
    if site.parcel_ids:
        features["gmina_plan_ogolny"] = gmina_plan_fact(site.parcel_ids[0], layers.plan_register)
    features["residential_min_m"] = residential_fact(site.geom, layers.residential)
    features["dist_public_road_m"] = public_road_fact(site.geom, layers.roads)
    features["residential_clear_ha"] = residential_clear_fact(
        site.geom, layers.residential, cfg.hard_filters["residential_within_m"].threshold_m or 150.0
    )
    features.update(built_up_facts(site.geom, layers.buildings))
    if FREE_LAND_FLAG in site.flags and layers.buildings is not None:
        b = layers.buildings
        features["cut_from_built_up"] = _fact(True, b.source_id, b.as_of, b.confidence)
    features.update(constraint_facts(site.geom, layers.constraints))
    features.update(nature_distance_facts(site.geom, layers.nature))
    if site.site_id in layers.soil_iii:
        features["soil_class_iii_pct"] = layers.soil_iii[site.site_id]
    if site.site_id in layers.expansion_ha:
        features["expansion_ha"] = layers.expansion_ha[site.site_id]
    return SiteFeatures(**features)
