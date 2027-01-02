"""One search run for an area: the funnel from grid buffers to scored sites (PLAN.md, Phase 1.5).

Stages, each counted in the report so a real run shows where candidates drop out:

1. Grid-first seed: the area within the pre-filter distance of a 110 kV line, a GPZ or a 220/400 kV node,
   cut to the search area (usually one powiat). The seed area picks the tiles and errs on the wide side; the
   parcels in it are then held to the exact distances (`near_grid`). A parcel is kept only by the area holding
   its representative point, so neighbouring powiats never build a site from the same parcel (`owned_by`).
2. Parcels: fetched by 1 km tiles that touch the seed (`fetch_parcels` is injected, so tests stay offline).
3. Clusters: adjacent parcels become sites. Clusters under `target.ha_min` (or under the minimum of the
   `area_zones` circle they lie in) are counted and dropped here; scoring them would only add rows that the
   area hard filter excludes anyway.
4. Score: features from the loaded layers, hard filters, weighted score.
5. Small plots: single parcels of `small.ha_min`–`small.ha_max` ha (not part of a site from step 3) inside the
   tighter grid buffers of `small.grid60`, scored with their own size range. Only those with a 60 MW grid tier
   are kept (`scoring/grid60.py`); they are stored with `kind = small`.

Only the grid-first seed exists so far; the zoning seed (land in a strefa gospodarcza far from the grid) is
not built. Zoning comes from the RU layers in `layers.zoning` and, for sites the hard filters keep, from
KIMPZP point samples (`sample_zoning`), which outrank the RU layers. Layers that are not loaded stay missing
in the facts, never zero.
"""

from __future__ import annotations

import math
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from datetime import datetime

import geopandas as gpd
import numpy as np
import shapely
from shapely import box, union_all
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.config import Prefilter, ProfilesConfig, ScoringConfig
from dclh_pipeline.model.features import GeomIndex, GridIndex, SiteLayers, ZoningLayer
from dclh_pipeline.model.free_land import CUT_FLAG, split_free_land
from dclh_pipeline.model.joining import Piece, border_pieces
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.model.sites import Parcel, Site, cluster_sites, expansion_ha, parcel_site
from dclh_pipeline.profiles import Category, profile_verdicts
from dclh_pipeline.scoring.grid60 import Grid60Tier
from dclh_pipeline.scoring.run import ScoredSite, score_candidates
from dclh_pipeline.scoring.types import Fact
from dclh_pipeline.scoring.zones import area_zone, split_minimum, zoned_config, zoned_profiles
from dclh_pipeline.sources.egib import TILE_M, BBox, tile_bbox

M_PER_KM = 1000.0
BUFFER_SEGMENTS = 8  # quarter-circle segments; plenty for a 3–25 km buffer
# A buffer polygon has its corners on the circle and its sides inside it, up to 120 m inside at 25 km. This
# much wider, its sides touch the circle, so the seed covers every point within the distance.
BUFFER_WIDEN = 1 / math.cos(math.pi / (4 * BUFFER_SEGMENTS))

ParcelFetcher = Callable[[list[BBox]], gpd.GeoDataFrame]
# Asks KIMPZP for the given sites; returns their zoning layer and the count of answers by status.
ZoningSampler = Callable[[list[Site]], tuple[ZoningLayer, dict[str, int]]]
# Asks KIUG for the given sites; returns the estimated class III share per site_id and the answers by status.
SoilSampler = Callable[[list[Site]], tuple[dict[str, Fact[float]], dict[str, int]]]


@dataclass
class SearchReport:
    seed_area_km2: float = 0.0
    tiles: int = 0
    parcels_fetched: int = 0
    parcels_in_seed: int = 0
    parcels_below_min: int = 0
    clusters: int = 0
    clusters_below_min_area: int = 0
    clusters_cut_free: int = 0  # built-up clusters whose unbuilt part became a site of its own
    scored: int = 0
    excluded: int = 0
    small_candidates: int = 0  # parcels in the small size range near enough to the grid
    small_kept: int = 0  # of those, with a 60 MW grid tier
    small_strong: int = 0
    kimpzp_answers: dict[str, int] = field(default_factory=dict)  # KIMPZP answers by status
    kiug_answers: dict[str, int] = field(default_factory=dict)  # KIUG soil-class answers by status
    sampling_skipped: int = 0  # kept sites not sampled: red in every profile whatever zoning and soil say
    zoning: dict[str, int] = field(default_factory=dict)  # kept (not excluded) sites by zoning value
    seconds: dict[str, float] = field(default_factory=dict)

    def lines(self) -> list[tuple[str, str]]:
        return [
            ("Obszar zasilania (seed), km²", f"{self.seed_area_km2:,.0f}"),
            ("Kafelki 1 km do pobrania", str(self.tiles)),
            ("Działki pobrane", str(self.parcels_fetched)),
            ("Działki w obszarze seed", str(self.parcels_in_seed)),
            ("  pominięte (poniżej min. powierzchni działki)", str(self.parcels_below_min)),
            ("Klastry (lokalizacje)", str(self.clusters)),
            ("  poniżej minimalnej powierzchni", str(self.clusters_below_min_area)),
            ("  zabudowane, z wydzieloną wolną częścią", str(self.clusters_cut_free)),
            ("Ocenione", str(self.scored)),
            ("  wykluczone twardymi filtrami", str(self.excluded)),
            ("Małe działki (do 2 ha) blisko sieci", str(self.small_candidates)),
            ("  z oceną sieci 60 MW+", str(self.small_kept)),
            ("Pominięte w KIMPZP i KIUG (czerwone w obu profilach)", str(self.sampling_skipped)),
            ("    w tym prawdopodobnie", str(self.small_strong)),
            *((f"KIMPZP odpowiedzi: {status}", str(n)) for status, n in sorted(self.kimpzp_answers.items())),
            *((f"KIUG odpowiedzi: {status}", str(n)) for status, n in sorted(self.kiug_answers.items())),
            *((f"Przeznaczenie (niewykluczone): {kind}", str(n)) for kind, n in sorted(self.zoning.items())),
            *((f"Czas: {name}, s", f"{sec:.1f}") for name, sec in self.seconds.items()),
        ]


class SearchDeadlineError(RuntimeError):
    """The night window closed while a search was running. Raised only between steps: nothing is half done."""

    def __init__(self, step: str) -> None:
        super().__init__(f"the night window closed before the step '{step}'")
        self.step = step


class SamplingAbortedError(RuntimeError):
    """Raised inside a sampler to stop it because the other sampler, running at the same time, failed."""


@dataclass(frozen=True)
class SearchResult:
    scored: list[ScoredSite]
    report: SearchReport
    border_pieces: list[Piece] | None = None  # None: joining across powiats is off


def _prefilter_limits(grid: GridIndex, prefilter: Prefilter) -> tuple[tuple[GeomIndex, float], ...]:
    """The grid layers with their pre-filter distance in metres, the same ones as `passes_grid_prefilter`."""
    return (
        (grid.line110.geoms, prefilter.line110_km * M_PER_KM),
        (grid.gpz110.geoms, prefilter.gpz110_km * M_PER_KM),
        (grid.node.geoms, prefilter.node_220_400_km * M_PER_KM),
    )


def grid_seed_area(area: BaseGeometry, grid: GridIndex, prefilter: Prefilter) -> BaseGeometry:
    """Union of the pre-filter buffers around 110 kV lines, GPZs and 220/400 kV nodes, cut to `area`.

    Covers every point of `area` within the distances, and up to 0.5% of the distance more (`BUFFER_WIDEN`):
    enough to choose tiles. `near_grid` decides about a parcel.
    """
    buffers: list[BaseGeometry] = []
    for index, limit_m in _prefilter_limits(grid, prefilter):
        # Only geometry that can reach the area matters, which keeps the 25 km node buffers cheap.
        buffers.extend(
            g.buffer(limit_m * BUFFER_WIDEN, quad_segs=BUFFER_SEGMENTS) for g in index.within_m(area, limit_m)
        )
    if not buffers:
        return area.intersection(box(0, 0, 0, 0))  # empty
    return union_all(buffers).intersection(area)


def near_grid(
    parcels: gpd.GeoSeries, area: BaseGeometry, grid: GridIndex, prefilter: Prefilter
) -> np.ndarray:
    """Which parcels have land in `area` within a pre-filter distance (at the limit counts). Exact."""
    # Only the part inside the area counts, as in the seed: the tiles beyond it are not fetched on purpose.
    # Cutting is slow (0.25 ms a parcel, minutes for a powiat), so only the few on the border are cut.
    parts = parcels.to_numpy().copy()
    shapely.prepare(area)
    crossing = ~shapely.covers(area, parts)
    parts[crossing] = shapely.intersection(parts[crossing], area)
    near = np.zeros(len(parts), dtype=bool)
    for index, limit_m in _prefilter_limits(grid, prefilter):
        near |= index.any_within_m(parts, limit_m)
    return near


def owned_by(points: gpd.GeoSeries, area: BaseGeometry, before: BaseGeometry | None = None) -> np.ndarray:
    """Which representative points belong to `area`: each point to exactly one of neighbouring areas.

    A point inside an area is that area's. A point exactly on a shared border is in neither, so the area that
    comes first takes it: `before` is the land of the neighbours that come before this one.
    """
    at = points.to_numpy()
    shapely.prepare(area)  # a powiat has thousands of corners: unprepared, each point walks all of them
    on_border = shapely.touches(area, at)
    if before is not None:
        shapely.prepare(before)
        on_border &= ~shapely.intersects(before, at)
    return np.asarray(shapely.contains(area, at) | on_border, dtype=bool)


def seed_tiles(seed: BaseGeometry, size_m: float = TILE_M) -> list[BBox]:
    """The aligned tiles that actually touch the seed (not its whole bounding box)."""
    if seed.is_empty:
        return []
    return [t for t in tile_bbox(seed.bounds, size_m) if seed.intersects(box(*t))]


def run_search(
    area: BaseGeometry,
    layers: SiteLayers,
    cfg: ScoringConfig,
    fetch_parcels: ParcelFetcher,
    *,
    parcels_as_of: datetime | None = None,
    sample_zoning: ZoningSampler | None = None,
    sample_soil: SoilSampler | None = None,
    should_stop: Callable[[], bool] | None = None,
    profiles: ProfilesConfig | None = None,
    abort_sampling: Callable[[], None] | None = None,
    areas_before: BaseGeometry | None = None,
    powiat: str | None = None,
) -> SearchResult:
    """Search `area` (EPSG:2180) and return every scored site with the funnel counts.

    `should_stop` is asked before the steps that take long (scoring, KIMPZP and KIUG sampling); when it says
    yes the search raises `SearchDeadlineError` and returns nothing, so no half-scored sites get written.

    `areas_before` is the land of the neighbouring areas that take a parcel lying exactly on the shared border
    (`owned_by`); without it this area keeps such a parcel.

    With `powiat` (the code of `area`) the result also lists its clusters that reach the border.

    `sample_zoning` and `sample_soil` are asked only about the sites the hard filters keep: an excluded site's
    zoning or soil changes nothing, and KIMPZP and KIUG each cost a request per sampled point. The soil share
    feeds only a penalty, so the rescore cannot exclude a kept site on it.

    With `profiles`, a kept site that is already red in every profile for a reason other than zoning is not
    sampled either (`red_whatever_the_samples`): no answer can change its verdict, and it costs about three
    KIMPZP and up to five KIUG requests at one per second. Its zoning and soil stay unknown.

    KIMPZP (mapy.geoportal.gov.pl) and KIUG (integracja.gugik.gov.pl) are on different hosts and need only the
    kept sites, so they run at the same time on two threads; each host keeps its own request interval. When
    one sampler fails, `abort_sampling` is called so the other can stop at its next point (raising
    `SamplingAbortedError`), both threads are waited for, and the first failure is raised.
    """
    if layers.grid is None:
        raise ValueError("search needs the grid layer: load OSM power first (dclh fetch osm_power)")
    grid = layers.grid
    report = SearchReport()

    started = time.monotonic()
    seed = grid_seed_area(area, layers.grid, cfg.prefilter)
    tiles = seed_tiles(seed)
    report.seed_area_km2 = seed.area / 1e6
    report.tiles = len(tiles)
    report.seconds["seed"] = time.monotonic() - started

    started = time.monotonic()
    fetched = fetch_parcels(tiles) if tiles else None
    report.seconds["parcels"] = time.monotonic() - started
    if fetched is None or fetched.empty:
        return SearchResult([], report, None if powiat is None else [])
    _checkpoint(should_stop, "cluster and score")
    report.parcels_fetched = len(fetched)

    started = time.monotonic()
    # A parcel on a powiat border touches two seeds. It belongs to the powiat holding its representative
    # point, so no parcel (and no site_id, which hashes the parcel set) is searched by two powiats.
    owned = fetched[
        fetched.geometry.intersects(seed)
        & owned_by(fetched.geometry.representative_point(), area, areas_before)
    ]
    in_seed = owned[near_grid(owned.geometry, area, grid, cfg.prefilter)]
    report.parcels_in_seed = len(in_seed)
    # No zoning layer yet, so zone_id is None. Small lots are dropped first and oversized clusters are cut,
    # otherwise adjacency chains a whole town into one site.
    big_enough = in_seed[in_seed.geometry.area / 10_000 >= cfg.search.min_parcel_ha]
    report.parcels_below_min = len(in_seed) - len(big_enough)
    parcels = [
        Parcel(str(pid), None, geom)
        for pid, geom in zip(big_enough["parcel_id"], big_enough.geometry, strict=True)
    ]
    # Apply the local area minimum both when merging cut pieces and when filtering finished sites.
    sites = cluster_sites(
        parcels,
        mw_per_ha=cfg.target.mw_per_ha,
        split_suggestion_ha=cfg.target.large_site_split_ha,
        max_site_ha=cfg.target.large_site_split_ha,
        min_piece_ha=split_minimum(cfg, area),
    )
    if cfg.search.split_free_land and profiles is not None and layers.buildings is not None:
        parcel_of = {p.parcel_id: p for p in parcels}
        cut = [
            split_free_land(
                s,
                parcel_of,
                layers.buildings,
                built_up_pct_over=profiles.hard.built_up_pct_over,
                minimum_ha=lambda geom: zoned_config(cfg, area_zone(cfg, geom)).target.ha_min,
                industrial=layers.industrial,
                grid=grid,
                mw_per_ha=cfg.target.mw_per_ha,
                split_suggestion_ha=cfg.target.large_site_split_ha,
            )
            for s in sites
        ]
        report.clusters_cut_free = sum(len(c) > 1 for c in cut)
        sites = [s for c in cut for s in c]
    report.clusters = len(sites)
    big = [
        replace(s, flags=[*s.flags, "seed_grid"])
        for s in sites
        if s.area_ha >= zoned_config(cfg, area_zone(cfg, s.geom)).target.ha_min
    ]
    report.clusters_below_min_area = len(sites) - len(big)
    # Expansion land: every fetched parcel counts, also the small lots and other powiats' parcels, but not the
    # built-up land a free part was just cut from.
    cut_off = {pid for s in sites if CUT_FLAG in s.flags for pid in s.parcel_ids}
    around = fetched[~fetched["parcel_id"].astype(str).isin(cut_off)] if cut_off else fetched
    expansion = expansion_ha(big, [str(p) for p in around["parcel_id"]], list(around.geometry))
    layers = replace(
        layers,
        expansion_ha={
            sid: Fact(ha, "egib", parcels_as_of, Confidence.VERIFIED) for sid, ha in expansion.items()
        },
    )
    report.seconds["cluster"] = time.monotonic() - started

    started = time.monotonic()
    scored = score_candidates(big, layers, cfg, parcels_as_of=parcels_as_of)
    report.scored = len(scored)
    report.excluded = sum(1 for s in scored if s.score.excluded)
    report.seconds["score"] = time.monotonic() - started

    started = time.monotonic()
    small = small_candidates(in_seed, big, grid, cfg)
    report.small_candidates = len(small)
    scored_small = score_candidates(small, layers, cfg, parcels_as_of=parcels_as_of, kind="small")
    report.small_kept = len(scored_small)
    report.small_strong = sum(1 for s in scored_small if _strong(s))
    report.seconds["small"] = time.monotonic() - started

    # Small plots of the "possible" tier are many and need a phone call to the DSO anyway; sampling them would
    # cost a KIMPZP and a KIUG request each.
    kept_scored = [s for s in scored if not s.score.excluded]
    kept_small_scored = [s for s in scored_small if not s.score.excluded and _strong(s)]
    if profiles is not None:
        hopeless = {
            s.site.site_id
            for s in (*kept_scored, *kept_small_scored)
            if red_whatever_the_samples(s, profiles)
        }
        report.sampling_skipped = len(hopeless)
        kept_scored = [s for s in kept_scored if s.site.site_id not in hopeless]
        kept_small_scored = [s for s in kept_small_scored if s.site.site_id not in hopeless]
    kept = [s.site for s in kept_scored]
    kept_small = [s.site for s in kept_small_scored]
    if (kept or kept_small) and (sample_zoning is not None or sample_soil is not None):
        # Skipping KIMPZP and KIUG would store sites with unknown zoning and soil over better data.
        _checkpoint(should_stop, "KIMPZP and KIUG sampling")
        to_sample = kept + kept_small
        zoning_answer, soil_answer = _sample_concurrently(
            None if sample_zoning is None else lambda: sample_zoning(to_sample),
            None if sample_soil is None else lambda: sample_soil(to_sample),
            report.seconds,
            abort_sampling,
        )
        sampled_layers = layers
        if zoning_answer is not None:
            sampled, report.kimpzp_answers = zoning_answer
            sampled_layers = replace(sampled_layers, zoning=(sampled, *layers.zoning))
        if soil_answer is not None:
            soil, report.kiug_answers = soil_answer
            sampled_layers = replace(sampled_layers, soil_iii=soil)
        rescored = score_candidates(kept, sampled_layers, cfg, parcels_as_of=parcels_as_of)
        rescored += score_candidates(
            kept_small, sampled_layers, cfg, parcels_as_of=parcels_as_of, kind="small"
        )
        by_id = {s.site.site_id: replace(s, depth=2) for s in rescored}  # asked: level 2, answer or none
        scored = [by_id.get(s.site.site_id, s) for s in scored]
        scored_small = [by_id.get(s.site.site_id, s) for s in scored_small]
    report.zoning = dict(
        Counter(
            s.features.zoning.value.value if s.features.zoning else "brak warstwy"
            for s in scored
            if not s.score.excluded
        )
    )
    pieces = None if powiat is None else border_pieces(sites, area, powiat)
    return SearchResult(scored + scored_small, report, pieces)


def _sample_concurrently[Z, S](
    zoning: Callable[[], Z] | None,
    soil: Callable[[], S] | None,
    seconds: dict[str, float],
    abort: Callable[[], None] | None,
) -> tuple[Z | None, S | None]:
    """Run the KIMPZP and KIUG samplers on two threads; time each into `seconds` ("kimpzp", "kiug").

    Returns only after both threads have ended, so nothing keeps running once the search moves on. On a
    failure `abort` tells the other sampler to stop, and the first exception (in finishing order) is raised:
    the root cause, not the sibling's `SamplingAbortedError`.
    """

    def timed[T](name: str, fn: Callable[[], T]) -> Callable[[], T]:
        def run() -> T:
            started = time.monotonic()
            try:
                return fn()
            finally:
                seconds[name] = time.monotonic() - started

        return run

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="sampling") as pool:
        zoning_future = None if zoning is None else pool.submit(timed("kimpzp", zoning))
        soil_future = None if soil is None else pool.submit(timed("kiug", soil))
        futures: list[Future[Z] | Future[S]] = [f for f in (zoning_future, soil_future) if f is not None]
        first_error: BaseException | None = None
        for future in as_completed(futures):
            error = future.exception()
            if error is not None and first_error is None:
                first_error = error
                if abort is not None:
                    abort()
    if first_error is not None:
        raise first_error
    return (
        None if zoning_future is None else zoning_future.result(),
        None if soil_future is None else soil_future.result(),
    )


def _checkpoint(should_stop: Callable[[], bool] | None, step: str) -> None:
    if should_stop is not None and should_stop():
        raise SearchDeadlineError(step)


def red_whatever_the_samples(s: ScoredSite, profiles: ProfilesConfig) -> bool:
    """True when every profile already has a blocker that KIMPZP and KIUG cannot lift.

    Zoning blockers do not count (a sampled plan can replace them); soil never blocks. What is left (area,
    protected land, flood, forest, mining, heritage) comes from layers that are already loaded.
    """
    verdicts = profile_verdicts(s.features, zoned_profiles(profiles, s.zone)).values()
    return all(v.category is Category.RED and any(b.key != "zoning" for b in v.blockers) for v in verdicts)


def _strong(s: ScoredSite) -> bool:
    return s.grid60 is not None and s.grid60.value is Grid60Tier.STRONG


def small_candidates(
    parcels: gpd.GeoDataFrame, sites: list[Site], grid: GridIndex, cfg: ScoringConfig
) -> list[Site]:
    """Parcels of the small size range near enough to the grid for a tier, each as a site of its own.

    A parcel that is already part of a site of the minimum area stays in that site only.
    """
    g = cfg.small.grid60
    reach = Prefilter(
        line110_km=g.possible_line110_km, gpz110_km=g.possible_gpz110_km, node_220_400_km=g.strong_node_km
    )
    taken = {pid for s in sites for pid in s.parcel_ids}
    ha = parcels.geometry.area / 10_000
    sized = parcels[(ha >= cfg.small.ha_min) & (ha <= cfg.small.ha_max) & ~parcels["parcel_id"].isin(taken)]
    if sized.empty:
        return []
    near = grid_seed_area(union_all(list(sized.geometry)).envelope, grid, reach)
    return [
        parcel_site(Parcel(str(pid), None, geom), mw_per_ha=cfg.target.mw_per_ha)
        for pid, geom in zip(sized["parcel_id"], sized.geometry, strict=True)
        if geom.intersects(near)
    ]
