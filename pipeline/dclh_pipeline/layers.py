"""Layer loading shared by the nightly powiat search and a single-parcel check (PLAN.md, Sprawdź działkę).

Two halves, so both callers use one implementation:

- **Static layers** come from saved snapshots and do not depend on where you look: the grid, gas pipelines
  and runways, residential-cluster proxies, protected areas, DSO and PSE capacity, heat, PSI, big cities.
- **Area layers** are downloaded for a bounding box: flood zones, mining areas, BDOT10k buildings and
  forest, and the RU zoning layers. A search asks for a whole powiat, a check for a parcel's surroundings.

A `StepReporter` hears about each area step. A search uses `strict=True`: a failed download fails the
search, because without it a hard filter would silently not apply. A check uses `strict=False`: a failed
step is reported and its layers stay `None`; the scorer then treats the criteria they feed as missing,
never as "fine".
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol

import geopandas as gpd
from shapely import box, union_all
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.config import ScoringConfig, SourcesConfig
from dclh_pipeline.grid_capacity import (
    GridCapacity,
    apply_station_class_overrides,
    load_grid_capacity,
    load_station_class_overrides,
    upgrade_listed_stations,
)
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.model.features import (
    GeomIndex,
    GridIndex,
    Layer,
    NatureDistanceLayer,
    PvFarmLayer,
    RouteLayers,
    SiteLayers,
    ZoningLayer,
    build_grid_index,
)
from dclh_pipeline.model.osd import OsdLayer
from dclh_pipeline.model.planning import PlanOgolnyLayer, PlanRegister, build_plan_layer
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.model.psi import PsiLayer
from dclh_pipeline.model.sites import Site
from dclh_pipeline.model.zoning import mpzp_outline_kind, plan_ogolny_kind
from dclh_pipeline.scoring.level2 import KIMPZP_ANSWERED, KIUG_ANSWERED, Outcome, site_outcomes
from dclh_pipeline.scoring.types import Fact
from dclh_pipeline.settings import Settings
from dclh_pipeline.snapshots import Snapshot, SnapshotStore
from dclh_pipeline.sources.airports import airport_layer
from dclh_pipeline.sources.bdot10k import Bdot10kConnector
from dclh_pipeline.sources.egib import BBox
from dclh_pipeline.sources.gdos import GdosConnector, landscape_areas, nature_distance_layer, protected_areas
from dclh_pipeline.sources.heat import heat_town_layer
from dclh_pipeline.sources.isok import (
    PROBABILITY_02PCT,
    PROBABILITY_1PCT,
    IsokConnector,
    zones_with_probability,
)
from dclh_pipeline.sources.kimpzp import KimpzpConnector, site_points
from dclh_pipeline.sources.kimpzp import zoning_layer as kimpzp_zoning_layer
from dclh_pipeline.sources.kiug import KiugConnector, site_soil_points, soil_iii_facts
from dclh_pipeline.sources.midas import MidasConnector
from dclh_pipeline.sources.osm_industrial import industrial_layer, read_industrial
from dclh_pipeline.sources.osm_infra import airport_ols_layer, gas_zone_layer, read_infra
from dclh_pipeline.sources.osm_power import OsmPowerConnector, to_grid
from dclh_pipeline.sources.osm_rail import rail_layer, read_rail
from dclh_pipeline.sources.osm_res import pv_farm_layer, read_res, res_cluster_layer
from dclh_pipeline.sources.osm_route import (
    MOTORWAY,
    RIVER,
    read_route_lines,
)
from dclh_pipeline.sources.prg import PrgConnector, big_city_layer
from dclh_pipeline.sources.psi import load_psi_layer
from dclh_pipeline.sources.ru import (
    RuBudget,
    RuBudgetExhaustedError,
    RuMpzpConnector,
    RuOuzConnector,
    RuPlanActConnector,
    RuPlanOgolnyConnector,
    RuServiceError,
    load_plan_register,
    tiles_in,
)
from dclh_pipeline.sources.uke import telecom_node_layer
from dclh_pipeline.sources.ure_osd import load_osd_layer

log = logging.getLogger(__name__)

# Area steps, in the order they run. Keys are what a reporter and the check page see.
ROAD_MARGIN_M = 3_000.0  # how far beyond a check's window a road still counts as "the nearest one"
STEP_FLOOD, STEP_MINING, STEP_BDOT10K, STEP_ZONING = "flood", "mining", "bdot10k", "zoning"


class StepReporter(Protocol):
    """Hears about each loading step. `result` is the loaded layer(s) on success, for building findings."""

    def start(self, key: str) -> None: ...

    def finish(self, key: str, *, ok: bool, result: Any = None, error: str | None = None) -> None: ...


class NullReporter:
    def start(self, key: str) -> None:
        pass

    def finish(self, key: str, *, ok: bool, result: Any = None, error: str | None = None) -> None:
        pass


@dataclass(frozen=True)
class StaticLayers:
    prg_snapshot: Snapshot
    osm_snapshot: Snapshot
    admin: gpd.GeoDataFrame  # PRG voivodeships, powiats and gminas
    grid: GridIndex
    gas: Layer
    ols: Layer
    res_clusters: Layer
    capacity: GridCapacity
    protected: Layer
    landscape: Layer
    heat: Layer | None
    psi: PsiLayer | None
    big_cities: Layer
    plan_register: PlanRegister | None = None  # `dclh fetch ru_acts`
    telecom: Layer | None = None  # `dclh fetch uke`: SIIS fibre nodes
    pv_farms: PvFarmLayer | None = None  # OSM solar plants of 50 MW or more (B5.1)
    osd_private: OsdLayer | None = None  # `dclh fetch ure_osd`: private distribution operators (B5.2)
    nature: NatureDistanceLayer | None = None  # GDOŚ nearest-area distances (TAK 4.4)
    airports: Layer | None = None  # `connectivity.airports` in scoring.yaml
    rail: Layer | None = None  # OSM railway lines in use (TAK 1.24, context only)
    motorway: Layer | None = None  # OSM motorways, a crossing of the cable route proxy (C5)
    river: Layer | None = None  # OSM rivers and canals, ditto


@dataclass(frozen=True)
class AreaLayers:
    """Layers for one bounding box. `None`: the step failed or was skipped, so its facts stay missing."""

    flood: Layer | None = None  # 1% (and 10%) zones
    flood_02: Layer | None = None
    mining: dict[str, Layer] | None = None
    housing: Layer | None = None
    buildings: Layer | None = None  # every building, any function
    forest: Layer | None = None
    built_up: Layer | None = None  # BDOT10k built-up land (PTZB), for the cable route proxy
    roads: Layer | None = None  # public roads (BDOT10k): lines
    zoning: tuple[ZoningLayer, ...] = ()
    plan_ogolny: PlanOgolnyLayer | None = None


def load_static_layers(
    settings: Settings, config: SourcesConfig, cfg: ScoringConfig, store: SnapshotStore
) -> StaticLayers:
    """Build the static layers from saved snapshots. Needs `prg`, `osm_power` and `gdos`; the rest
    is optional.

    DSO capacity and the PSE lists are used when a good snapshot exists (`grid_capacity.py`); heat,
    PSI and the UKE fibre nodes when `dclh fetch heat|psi|uke` has run, the plan ogólny act list when
    `dclh fetch ru_acts` has. A source never fetched stays missing in the scores.
    """
    prg_snapshot, osm_snapshot = store.current("prg"), store.current("osm_power")
    gdos_snapshot = store.current("gdos")
    # gdos is required too: without it the protected-area exclusion would silently never apply.
    for name, snap in (("prg", prg_snapshot), ("osm_power", osm_snapshot), ("gdos", gdos_snapshot)):
        if snap is None:
            raise ValueError(f"no saved snapshot of {name!r}; run `dclh fetch {name}` first")
    assert prg_snapshot is not None and osm_snapshot is not None and gdos_snapshot is not None

    admin = PrgConnector(config.get("prg")).parse(prg_snapshot)
    substations, lines = to_grid(OsmPowerConnector(config.get("osm_power")).parse(osm_snapshot))
    # DSO capacity and PSE lists: optional; a source never fetched or imported stays missing in the scores.
    # They come before the grid index: a station a DSO list names is an operator GPZ (verified).
    grid_capacity = load_grid_capacity(store, config, substations, cfg)
    substations = upgrade_listed_stations(substations, grid_capacity.results)
    # The owner's hand-kept classes come last: they beat tags and lists.
    substations = apply_station_class_overrides(substations, load_station_class_overrides())
    grid = build_grid_index(substations, lines, as_of=osm_snapshot.fetched_at, source_id="osm_power")
    # Gas pipelines and runways from the same extract: estimated proxies, no public source exists.
    infra = read_infra(osm_snapshot.path)
    gas_layer = gas_zone_layer(infra, cfg.proxies.gas_zone_m, osm_snapshot.fetched_at)
    ols_layer = airport_ols_layer(infra, cfg.proxies.runway_min_m, osm_snapshot.fetched_at)
    res_objects = read_res(osm_snapshot.path)
    res_layer = res_cluster_layer(res_objects, osm_snapshot.fetched_at)
    pv_layer = pv_farm_layer(res_objects, osm_snapshot.fetched_at)
    rail = rail_layer(read_rail(osm_snapshot.path), osm_snapshot.fetched_at)
    motorway = river = None
    try:  # an informational layer must never stop a search
        route_lines = read_route_lines(osm_snapshot.path)
        motorway = _line_layer(route_lines[MOTORWAY], osm_snapshot.fetched_at)
        river = _line_layer(route_lines[RIVER], osm_snapshot.fetched_at)
    except Exception:
        log.exception("OSM route lines could not be read; route crossings stay missing")
    gdos = GdosConnector(config.get("gdos")).parse(gdos_snapshot)
    protected_layer = Layer(
        source_id="gdos",
        index=GeomIndex(protected_areas(gdos).geometry),
        as_of=gdos_snapshot.fetched_at,
        confidence=Confidence.VERIFIED,
    )
    # Penalty only: landscape parks and OChK must never reach the protected-area exclusion.
    landscape_layer = Layer(
        source_id="gdos",
        index=GeomIndex(landscape_areas(gdos).geometry),
        as_of=gdos_snapshot.fetched_at,
        confidence=Confidence.VERIFIED,
    )
    nature = nature_distance_layer(
        gdos, admin[admin["level"] == "country"].geometry, gdos_snapshot.fetched_at
    )
    # Bonus layers from saved snapshots; a source never fetched stays missing.
    gminas = admin[admin["level"] == "gmina"]
    return StaticLayers(
        prg_snapshot=prg_snapshot,
        osm_snapshot=osm_snapshot,
        admin=admin,
        grid=grid,
        gas=gas_layer,
        ols=ols_layer,
        res_clusters=res_layer,
        pv_farms=pv_layer,
        rail=rail,
        motorway=motorway,
        river=river,
        capacity=grid_capacity,
        protected=protected_layer,
        landscape=landscape_layer,
        nature=nature,
        heat=heat_town_layer(store, config.get("heat"), gminas),
        psi=load_psi_layer(store, config.get("psi"), gminas),
        big_cities=big_city_layer(gminas, cfg.connectivity.cities, prg_snapshot.fetched_at),
        plan_register=load_plan_register(store, config.get("ru_acts")),
        telecom=telecom_node_layer(store, config.get("uke")),
        osd_private=load_osd_layer(store, config.get("ure_osd"), admin),
        airports=airport_layer(cfg.connectivity),
    )


def _line_layer(lines: gpd.GeoSeries, as_of: datetime | None) -> Layer | None:
    """OSM lines as a layer; None when the extract has none, so their crossings stay missing."""
    if lines.empty:
        return None
    return Layer(source_id="osm_power", index=GeomIndex(lines), as_of=as_of, confidence=Confidence.ESTIMATED)


def powiat_unit(static: StaticLayers, teryt: str) -> Any:
    """The PRG row of a powiat (name, TERYT, geometry in EPSG:2180)."""
    admin = static.admin
    units = admin[
        (admin["level"] == "powiat") & (admin["teryt"].astype(str).str.lstrip("0") == teryt.lstrip("0"))
    ]
    if units.empty:
        raise ValueError(f"no powiat with TERYT {teryt!r} in the PRG snapshot")
    return units.iloc[0]


def powiats_before(static: StaticLayers, unit: Any) -> BaseGeometry | None:
    """The land of the neighbouring powiats with a lower TERYT: they take a parcel right on the border."""
    admin = static.admin
    powiats = admin[admin["level"] == "powiat"]
    lower = powiats[powiats["teryt"].astype(str).str.zfill(4) < str(unit["teryt"]).zfill(4)]
    touching = lower[lower.geometry.intersects(unit.geometry)]
    return None if touching.empty else union_all(list(touching.geometry))


def load_industrial(static: StaticLayers, area: BaseGeometry) -> Layer | None:
    """Industrial and brownfield areas around `area`: powered brownfields and the zoning fallback."""
    bounds = tuple(area.bounds)  # an area that meets a site inside `area` reaches into these bounds
    return industrial_layer(read_industrial(static.osm_snapshot.path, bounds), static.osm_snapshot.fetched_at)


def build_route_layers(static: StaticLayers, area: AreaLayers, powiat_area: BaseGeometry) -> RouteLayers:
    """The layers of the cable route proxy: built-up land and forest of the powiat (BDOT10k, so their shares
    cover only the part of a corridor inside `powiat_area`), GDOŚ protected areas, rail, motorways and rivers.
    A part that is not loaded stays None, so its numbers are missing."""

    def index(layer: Layer | None) -> GeomIndex | None:
        return None if layer is None else layer.index

    return RouteLayers(
        source_id="osm_power",
        as_of=static.osm_snapshot.fetched_at,
        confidence=Confidence.ESTIMATED,
        built_up=index(area.built_up),
        forest=index(area.forest),
        coverage=powiat_area,
        protected=static.protected.index,
        rail=index(static.rail),
        motorway=index(static.motorway),
        river=index(static.river),
    )


@contextmanager
def _step(reporter: StepReporter, key: str, strict: bool) -> Iterator[Callable[[Any], None]]:
    """Report one step. Yields a setter for the result; a failure is re-raised only when `strict`."""
    reporter.start(key)
    box_: list[Any] = [None]
    try:
        yield lambda value: box_.__setitem__(0, value)
    except Exception as exc:
        reporter.finish(key, ok=False, error=f"{type(exc).__name__}: {exc}")
        if strict:
            raise
        return
    reporter.finish(key, ok=True, result=box_[0])


def load_area_layers(
    client: PoliteClient,
    config: SourcesConfig,
    store: SnapshotStore,
    bbox: BBox,
    teryt: str,
    *,
    powiat_area: BaseGeometry,
    reporter: StepReporter | None = None,
    strict: bool = True,
    clip: BBox | None = None,
    ru_budget: RuBudget | None = None,
    ru_area: BaseGeometry | None = None,
) -> AreaLayers:
    """Download the area layers for `bbox`. BDOT10k is one zip per powiat; `clip` cuts its frames to a box.

    Flood zones (`isok`, 1% and 0.2%), mining areas (`midas`), residential and all buildings and forest
    (`bdot10k`) and RU plans (`ru`: MPZP outlines and plan ogólny zones) are downloaded now. With
    `strict` a failed download raises: without them the flood, mining and housing filters would
    silently not apply and zoning would read "unknown".

    `ru_budget` caps the RU requests. When it runs out the RU layers are left out (zoning reads "unknown", as
    for a place with no plan) instead of failing the search; `ru_budget.report()` says what happened.
    """
    reporter = reporter or NullReporter()
    flood = flood_02 = housing = all_buildings = forest = built_up = roads = None
    mining: dict[str, Layer] | None = None
    zoning: tuple[ZoningLayer, ...] = ()
    plan_ogolny: PlanOgolnyLayer | None = None

    with _step(reporter, STEP_FLOOD, strict) as done:
        connector = IsokConnector(config.get("isok"), bbox=bbox)
        snapshot = connector.fetch(client, store)
        data = connector.parse(snapshot)
        store.mark_good(snapshot)
        flood = Layer(
            source_id="isok",
            index=GeomIndex(zones_with_probability(data, PROBABILITY_1PCT)),
            as_of=snapshot.fetched_at,
            confidence=Confidence.VERIFIED,
        )
        flood_02 = Layer(
            source_id="isok",
            index=GeomIndex(zones_with_probability(data, PROBABILITY_02PCT)),
            as_of=snapshot.fetched_at,
            confidence=Confidence.VERIFIED,
        )
        done({"flood_10_or_1": flood, "flood_0_2": flood_02})

    with _step(reporter, STEP_MINING, strict) as done:
        connector_m = MidasConnector(config.get("midas"), bbox=bbox)
        snapshot_m = connector_m.fetch(client, store)
        midas = connector_m.parse(snapshot_m)
        store.mark_good(snapshot_m)
        mining = {
            kind: _midas_layer(midas, kind, snapshot_m.fetched_at)
            for kind in ("mining_area", "mining_terrain", "mineral_deposit")
            # A snapshot from before layer 0 was added did not ask for deposits: those facts stay missing
            # instead of reading "no deposit here".
            if kind != "mineral_deposit" or "mineral_deposit" in midas.attrs.get("kinds", ())
        }
        done(mining)

    with _step(reporter, STEP_BDOT10K, strict) as done:
        connector_b = Bdot10kConnector(config.get("bdot10k"), teryt=teryt)
        snapshot_b = connector_b.fetch(client, store)
        buildings = connector_b.parse(snapshot_b)
        store.mark_good(snapshot_b)
        # A box can't prove the axis order: the powiat's own buildings must lie in the powiat.
        if buildings.empty or not buildings.geometry.intersects(powiat_area).any():
            raise ValueError(f"BDOT10k: no residential building of powiat {teryt} lies inside it")
        every_building = connector_b.parse_all_buildings(snapshot_b)
        trees = connector_b.parse_forest(snapshot_b)
        public_roads = connector_b.parse_roads(snapshot_b)
        built_up_zones = connector_b.parse_built_up(snapshot_b)
        if clip is not None:
            window = box(*clip)
            buildings = buildings[buildings.geometry.intersects(window)]
            every_building = every_building[every_building.geometry.intersects(window)]
            trees = trees[trees.geometry.intersects(window)]
            built_up_zones = built_up_zones[built_up_zones.geometry.intersects(window)]
            # Roads are asked "how far is the nearest one", so they keep a wider margin than the other layers.
            public_roads = public_roads[public_roads.geometry.intersects(window.buffer(ROAD_MARGIN_M))]
        housing = Layer(
            source_id="bdot10k",
            index=GeomIndex(buildings.geometry),
            as_of=snapshot_b.fetched_at,
            confidence=Confidence.VERIFIED,
        )
        all_buildings = Layer(
            source_id="bdot10k",
            index=GeomIndex(every_building.geometry),
            as_of=snapshot_b.fetched_at,
            confidence=Confidence.VERIFIED,
        )
        forest = Layer(
            source_id="bdot10k",
            index=GeomIndex(trees.geometry),
            as_of=snapshot_b.fetched_at,
            confidence=Confidence.VERIFIED,
        )
        built_up = Layer(
            source_id="bdot10k",
            index=GeomIndex(built_up_zones.geometry),
            as_of=snapshot_b.fetched_at,
            confidence=Confidence.VERIFIED,
        )
        roads = Layer(
            source_id="bdot10k",
            index=GeomIndex(public_roads.geometry),
            as_of=snapshot_b.fetched_at,
            confidence=Confidence.VERIFIED,
        )
        done({"housing": housing, "buildings": all_buildings, "forest": forest, "roads": roads})

    with _step(reporter, STEP_ZONING, strict) as done:
        try:
            zoning, plan_ogolny = ru_zoning_layers(
                config, client, store, bbox, budget=ru_budget, area=ru_area
            )
        except (RuBudgetExhaustedError, RuServiceError) as exc:
            # All four RU layers or none: a plan layer built from some of them would read "no plan here" for
            # the tiles that were never fetched, which is not the same as "unknown".
            if ru_budget is not None:
                ru_budget.give_up(f"service error: {exc}")
            log.warning("RU zoning left out, every site's zoning stays unknown: %s", exc)
        done(zoning)

    return AreaLayers(
        flood=flood,
        flood_02=flood_02,
        mining=mining,
        housing=housing,
        buildings=all_buildings,
        forest=forest,
        built_up=built_up,
        roads=roads,
        zoning=zoning,
        plan_ogolny=plan_ogolny,
    )


def merge_area_layers(one: AreaLayers, two: AreaLayers) -> AreaLayers:
    """The layers of two neighbouring areas as one, for a site that lies in both.

    A layer missing on either side is missing here: half of it would read "nothing there" on the other half.
    Each keeps the older date. A shape downloaded for both sides counts once in every share of area, because
    those are taken of the union.
    """

    def older(a: datetime | None, b: datetime | None) -> datetime | None:
        return None if a is None or b is None else min(a, b)

    def both(a: Layer | None, b: Layer | None) -> Layer | None:
        if a is None or b is None:
            return None
        geoms = (*a.index.geoms, *b.index.geoms)
        attrs = (*(a.attrs or ({},) * len(a.index)), *(b.attrs or ({},) * len(b.index)))
        return Layer(a.source_id, GeomIndex(geoms), older(a.as_of, b.as_of), a.confidence, attrs)

    mining = None
    if one.mining is not None and two.mining is not None:
        merged = {k: both(one.mining[k], two.mining[k]) for k in one.mining.keys() & two.mining.keys()}
        mining = {k: layer for k, layer in merged.items() if layer is not None}
    zoning: tuple[ZoningLayer, ...] = ()
    if one.zoning and two.zoning:
        zoning = tuple(
            replace(a, as_of=older(a.as_of, b.as_of), zones=(*a.zones, *b.zones))
            for a, b in zip(one.zoning, two.zoning, strict=True)
        )
    plan = None
    if one.plan_ogolny is not None and two.plan_ogolny is not None:
        p, q = one.plan_ogolny, two.plan_ogolny
        plan = PlanOgolnyLayer(
            as_of=older(p.as_of, q.as_of),
            acts=(*p.acts, *q.acts),
            zones=(*p.zones, *q.zones),
            ouz=(*p.ouz, *q.ouz),
            mpzp_in_force=(*p.mpzp_in_force, *q.mpzp_in_force),
            mpzp_from=(*p.mpzp_from, *q.mpzp_from),
        )
    return AreaLayers(
        flood=both(one.flood, two.flood),
        flood_02=both(one.flood_02, two.flood_02),
        mining=mining,
        housing=both(one.housing, two.housing),
        buildings=both(one.buildings, two.buildings),
        forest=both(one.forest, two.forest),
        built_up=both(one.built_up, two.built_up),
        roads=both(one.roads, two.roads),
        zoning=zoning,
        plan_ogolny=plan,
    )


def ru_zoning_layers(
    config: SourcesConfig,
    client: PoliteClient,
    store: SnapshotStore,
    bbox: BBox,
    *,
    budget: RuBudget | None = None,
    area: BaseGeometry | None = None,
) -> tuple[tuple[ZoningLayer, ...], PlanOgolnyLayer]:
    """The RU zoning layers of one bbox, in order of precedence: MPZP procedures, then plan ogólny zones; and
    the plan ogólny layer (OUZ, plan acts, zone parameters) built from the same tables.

    An MPZP outline in force has no designations, so it does not decide the zoning (KIMPZP does, ahead of
    these layers). Plan ogólny drafts count only as a procedure for a strefa gospodarcza
    (`plan_ogolny_kind`).

    Raises `RuBudgetExhaustedError` when `budget` runs out and `RuServiceError` when the service gives no
    usable answer for part of the area; nothing is returned or saved as complete then.
    """
    spec = config.get("ru")
    if budget is not None:
        budget.tiles_total += 4 * len(tiles_in(bbox, area))  # four layers, each asked tile by tile
    mpzp = RuMpzpConnector(spec, bbox=bbox, budget=budget, area=area)
    pog = RuPlanOgolnyConnector(spec, bbox=bbox, budget=budget, area=area)
    layers = []
    tables: dict[str, gpd.GeoDataFrame] = {}
    as_of: datetime | None = None
    for connector in (mpzp, pog):
        snapshot = connector.fetch(client, store)
        table = connector.parse(snapshot)
        store.mark_good(snapshot)
        tables[connector.layer] = table
        as_of = snapshot.fetched_at
        if connector is pog:
            kinds = [
                plan_ogolny_kind(z, s) for z, s in zip(table["zone_href"], table["status_href"], strict=True)
            ]
        else:
            kinds = [mpzp_outline_kind(s) for s in table["status_href"]]
        zones = tuple((k, g) for k, g in zip(kinds, table.geometry, strict=True) if k is not None)
        layers.append(ZoningLayer("ru", snapshot.fetched_at, zones))
    for extra in (
        RuOuzConnector(spec, bbox=bbox, budget=budget, area=area),
        RuPlanActConnector(spec, bbox=bbox, budget=budget, area=area),
    ):
        snapshot = extra.fetch(client, store)
        tables[extra.layer] = extra.parse(snapshot)
        store.mark_good(snapshot)
    plan = build_plan_layer(
        tables[pog.layer],
        tables[RuOuzConnector.layer],
        tables[RuPlanActConnector.layer],
        tables[mpzp.layer],
        as_of,
    )
    return tuple(layers), plan


def _midas_layer(midas: gpd.GeoDataFrame, kind: str, as_of: datetime) -> Layer:
    rows = midas[midas["kind"] == kind]
    return Layer(
        source_id="midas",
        index=GeomIndex(rows.geometry),
        as_of=as_of,
        confidence=Confidence.VERIFIED,
        attrs=tuple(
            {"name": str(n), "mineral": str(m), "status": str(s), "source_date": str(d)}
            for n, m, s, d in zip(
                rows["name"], rows["mineral"], rows["status"], rows["source_date"], strict=True
            )
        )
        if kind == "mineral_deposit"
        else (),
    )


def build_site_layers(
    static: StaticLayers,
    area: AreaLayers,
    industrial: Layer | None,
    route: RouteLayers | None = None,
) -> SiteLayers:
    """Everything a site's features come from. A layer that is `None` stays out: its facts are missing."""
    constraints: dict[str, Layer] = {"protected_nature": static.protected}
    constraints.update(
        {
            key: layer
            for key, layer in (
                ("flood_10_or_1", area.flood),
                ("flood_0_2", area.flood_02),
                ("landscape_park_or_ochk", static.landscape),
                ("gas_pipeline_zone", static.gas),
                ("airport_ols", static.ols),
                ("forest", area.forest),
            )
            if layer is not None
        }
    )
    constraints.update(area.mining or {})
    return SiteLayers(
        grid=static.grid,
        zoning=area.zoning,
        plan_ogolny=area.plan_ogolny,
        plan_register=static.plan_register,
        residential=area.housing,
        buildings=area.buildings,
        roads=area.roads,
        industrial=industrial,
        constraints=constraints,
        capacity=static.capacity.capacity,
        pse_closed=static.capacity.pse_closed,
        pse_odb=static.capacity.pse_odb,
        pse_planned=static.capacity.pse_planned,
        heat=static.heat,
        telecom=static.telecom,
        psi=static.psi,
        big_cities=static.big_cities,
        res_clusters=static.res_clusters,
        pv_farms=static.pv_farms,
        osd_private=static.osd_private,
        nature=static.nature,
        airports=static.airports,
        rail=static.rail,
        route=route,
    )


_STATIC_CACHE: dict[str, Any] = {"key": None, "layers": None}


def snapshot_key(store: SnapshotStore) -> tuple[tuple[str, int, int], ...]:
    """What changed on disk: each source's manifest (name, mtime, size); `dclh fetch` appends a line."""
    root = store.root
    return tuple(
        sorted((m.parent.name, m.stat().st_mtime_ns, m.stat().st_size) for m in root.glob("*/manifest.jsonl"))
    )


def cached_static_layers(
    settings: Settings, config: SourcesConfig, cfg: ScoringConfig, store: SnapshotStore
) -> tuple[StaticLayers, bool]:
    """The static layers, built once per process and rebuilt when any snapshot changes.

    Returns (layers, from_cache). The check worker keeps them between jobs; a nightly search builds its own.
    """
    key = snapshot_key(store)
    if _STATIC_CACHE["layers"] is not None and _STATIC_CACHE["key"] == key:
        return _STATIC_CACHE["layers"], True
    layers = load_static_layers(settings, config, cfg, store)
    _STATIC_CACHE["key"], _STATIC_CACHE["layers"] = key, layers
    return layers, False


def zoning_sampler(
    client: PoliteClient,
    config: SourcesConfig,
    store: SnapshotStore,
    before_request: Callable[[], None] | None = None,
    outcomes: dict[str, Outcome] | None = None,
) -> Callable[[list[Site]], tuple[ZoningLayer, dict[str, int]]]:
    """KIMPZP point samples for the sites; a gmina server that is down leaves that point without a plan.

    `outcomes`, when given, gets what came of each site (`level2.site_outcomes`).

    `before_request` runs before each point and may raise to stop the sampling (the night window closed).
    """

    def sample(sites: list[Site]) -> tuple[ZoningLayer, dict[str, int]]:
        connector = KimpzpConnector(
            config.get("kimpzp"), points=site_points(sites), before_request=before_request
        )
        snapshot = connector.fetch(client, store)
        answers = connector.parse(snapshot)
        store.mark_good(snapshot)
        counts = {str(k): int(v) for k, v in answers["status"].value_counts().items()}
        if outcomes is not None:
            outcomes.update(site_outcomes(answers, KIMPZP_ANSWERED))
        return kimpzp_zoning_layer(sites, answers, snapshot.fetched_at), counts

    return sample


def soil_sampler(
    client: PoliteClient,
    config: SourcesConfig,
    store: SnapshotStore,
    cfg: ScoringConfig,
    before_request: Callable[[], None] | None = None,
    outcomes: dict[str, Outcome] | None = None,
) -> Callable[[list[Site]], tuple[dict[str, Fact[float]], dict[str, int]]]:
    """KIUG soil samples for the given sites. `before_request` and `outcomes`: see `zoning_sampler`."""

    def sample(sites: list[Site]) -> tuple[dict[str, Fact[float]], dict[str, int]]:
        points = site_soil_points(sites, cfg.search.soil_points_per_site)
        connector = KiugConnector(config.get("kiug"), points=points, before_request=before_request)
        snapshot = connector.fetch(client, store)
        answers = connector.parse(snapshot)
        store.mark_good(snapshot)
        counts = {str(k): int(v) for k, v in answers["status"].value_counts().items()}
        if outcomes is not None:
            outcomes.update(site_outcomes(answers, KIUG_ANSWERED))
        return soil_iii_facts(answers, snapshot.fetched_at), counts

    return sample


def release_static_layers() -> bool:
    """Drop the cached static layers and give the memory back. True when there was something to drop.

    They take several hundred MB, and the OSM parse of the nightly search refuses to start without 800 MB free
    on the host, so a worker that is idle must not hold them.
    """
    had = _STATIC_CACHE["layers"] is not None
    _STATIC_CACHE["key"] = _STATIC_CACHE["layers"] = None
    if had:
        import contextlib
        import ctypes
        import gc

        gc.collect()
        with contextlib.suppress(OSError):  # glibc keeps freed pages; ask it to return them to the system
            ctypes.CDLL("libc.so.6").malloc_trim(0)
    return had
