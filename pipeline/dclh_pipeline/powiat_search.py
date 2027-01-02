"""Search one powiat end to end, and pick which powiats to search each night (PLAN.md, Phase 1.5).

Shared by `dclh search` (a manual run that prints the funnel) and the `search` and `plan_searches` jobs, so a
nightly run and a manual run use the same code. The planner only chooses; the search job does the work.
"""

from __future__ import annotations

import errno
import json
import logging
import shutil
import statistics
import tempfile
import threading
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from shapely import union_all
from shapely.geometry.base import BaseGeometry
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from dclh_pipeline.config import ScoringConfig, SourcesConfig, load_profiles, load_scoring, load_sources
from dclh_pipeline.db.models import JobRow, SearchRunRow
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.layers import (
    STEP_ZONING,
    AreaLayers,
    StaticLayers,
    build_route_layers,
    build_site_layers,
    load_area_layers,
    load_industrial,
    load_static_layers,
    merge_area_layers,
    powiat_unit,
    powiats_before,
    soil_sampler,
    zoning_sampler,
)
from dclh_pipeline.model.features import RouteLayers
from dclh_pipeline.model.joining import Joined, Piece, join_pieces
from dclh_pipeline.parcel_check import check_buffer_m
from dclh_pipeline.response_cache import ResponseCache
from dclh_pipeline.scoring.rating import OUTSIDE_AOI_KEY
from dclh_pipeline.scoring.run import ScoredSite, score_candidates
from dclh_pipeline.scoring.types import SiteFeatures
from dclh_pipeline.scoring.zones import area_zone, zoned_config
from dclh_pipeline.search import (
    SamplingAbortedError,
    SearchDeadlineError,
    SearchResult,
    SoilSampler,
    ZoningSampler,
    run_search,
)
from dclh_pipeline.settings import Settings, get_settings
from dclh_pipeline.snapshots import Snapshot, SnapshotStore
from dclh_pipeline.sources.egib import EgibConnector
from dclh_pipeline.sources.prg import PrgConnector
from dclh_pipeline.sources.ru import RuBudget

WARSAW = ZoneInfo("Europe/Warsaw")

# The nightly search window, Warsaw time. The scheduler queues `plan_searches` at WINDOW_START_HOUR (the
# `plan_searches` line of infra/crontab; a test keeps the two in step) and every search it queues gets a
# deadline at the next WINDOW_END_HOUR. Change the window here and in that crontab line.
WINDOW_START_HOUR = 21
WINDOW_END_HOUR = 7
# Answers are reused this long, so a monthly refresh reads last month's downloads instead of asking again.
SEARCH_CACHE_TTL = timedelta(days=40)
# The cache grew about 1.5 GB a night and filled the VPS disk on 30.10.2026; older answers go first.
# Measured 15/16.12.2026: a search adds 0.01-0.33 GB (about 0.17 GB on average) and only 1-3% of its requests
# hit the cache, so 1.5 GB keeps roughly the last 8 powiats' answers. That covers a resumed powiat from the
# night before; a monthly re-search downloads again (it did at the old 4 GB cap too).
SEARCH_CACHE_MAX_BYTES = 3 * 1024**3 // 2
# 30.10.2026: a search wrote about 8 GB of plain EGiB pages to disk (they are gzipped since). Measured
# 15/16.12.2026 over 6 searches: free space fell by at most 0.33 GB during a search, temp files peaked at
# 12 MB. 3 GB is about 9 times that peak.
MIN_FREE_DISK_GB = 3
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


log = logging.getLogger(__name__)


def make_room(settings: Settings) -> None:
    """Prune the answer cache, then raise `OSError(ENOSPC)` unless the data and temp folders have room.

    A search that runs out of disk halfway fails late and can take the database down with it, so it stops
    here instead. The error is the host's, not the powiat's: the search job does not count it as an attempt.
    """
    cache = ResponseCache(settings.data_dir / "http-cache", SEARCH_CACHE_TTL)
    removed, freed = cache.prune(SEARCH_CACHE_MAX_BYTES)
    if removed:
        log.info("answer cache: %s answers deleted, %.1f GB freed", removed, freed / 1024**3)
    for folder in (settings.data_dir, Path(tempfile.gettempdir())):
        free_gb = shutil.disk_usage(folder).free / 1024**3
        if free_gb < MIN_FREE_DISK_GB:
            raise OSError(
                errno.ENOSPC,
                f"only {free_gb:.1f} GB free in {folder}, a search wants at least {MIN_FREE_DISK_GB} GB; "
                "free some space (docs/RUNBOOK.md, Disk space) and the planner will retry the powiat",
            )


@dataclass(frozen=True)
class PowiatSearch:
    teryt: str
    name: str
    result: SearchResult
    scored_at: datetime
    seconds: float
    cache_hits: int = 0  # answers served from the response cache, and requests that went out
    cache_misses: int = 0
    ru: dict[str, Any] = field(default_factory=dict)  # `RuBudget.report()`: what the RU service cost this run


class _StepTimer:
    """A `StepReporter` that times each area-layer step, so the run summary shows where a slow night went."""

    def __init__(self) -> None:
        self.seconds: dict[str, float] = {}
        self._started = 0.0

    def start(self, key: str) -> None:
        self._started = time.monotonic()

    def finish(self, key: str, *, ok: bool, result: Any = None, error: str | None = None) -> None:
        name = "area_ru" if key == STEP_ZONING else f"area_{key}"
        self.seconds[name] = time.monotonic() - self._started


def too_built_up(f: SiteFeatures, pct_over: float) -> bool:
    """Rejected for its buildings in every profile, and not a powered brownfield (`profiles._built_up`)."""
    brownfield = f.powered_brownfield is not None and f.powered_brownfield.value
    return f.built_up_pct is not None and f.built_up_pct.value > pct_over and not brownfield


def score_joined(
    joined: Sequence[Joined],
    own: str,
    static: StaticLayers,
    own_layers: AreaLayers,
    load_neighbour: Callable[[str, BaseGeometry], AreaLayers],
    cfg: ScoringConfig,
) -> list[ScoredSite]:
    """Score the sites that lie in more than one powiat, each with the layers of all its powiats.

    `load_neighbour(teryt, area)` gives the layers of one neighbour around the joined sites; it is asked once
    per neighbour. A joined site below the minimum area is left out, like any other cluster. When the layers
    of a neighbour cannot be loaded, the sites it shares are left out too and their parts stay on the list:
    half the layers would hide a flood zone or a house, and the rest of the search is still good.

    With `search.split_free_land` a joined site rejected for its buildings is left out as well: joining a free
    part with the halls across the border would hide it again.
    """
    big = [
        j for j in joined if j.site.area_ha >= zoned_config(cfg, area_zone(cfg, j.site.geom)).target.ha_min
    ]
    neighbours = {}
    for t in sorted({t for j in big for t in j.powiats} - {own}):
        try:
            neighbours[t] = load_neighbour(t, union_all([j.site.geom for j in big if t in j.powiats]))
        except SearchDeadlineError:
            raise
        except Exception:
            log.exception("layers of powiat %s could not be read; its land is not joined this time", t)
    big = [j for j in big if set(j.powiats) - {own} <= neighbours.keys()]
    out = []
    for group in sorted({frozenset(j.powiats) for j in big}, key=sorted):
        layers = own_layers
        for t in sorted(group - {own}):
            layers = merge_area_layers(layers, neighbours[t])
        of_group = {j.site.site_id: j for j in big if frozenset(j.powiats) == group}
        land = union_all([j.site.geom for j in of_group.values()])
        site_layers = build_site_layers(static, layers, load_industrial(static, land))
        scored = score_candidates([j.site for j in of_group.values()], site_layers, cfg)
        if cfg.search.split_free_land:
            limit = load_profiles().hard.built_up_pct_over
            scored = [s for s in scored if not too_built_up(s.features, limit)]
        out += [replace(s, powiats=of_group[s.site.site_id].powiats) for s in scored]
    return out


def search_powiat(
    teryt: str,
    settings: Settings | None = None,
    *,
    not_after: datetime | None = None,
    neighbour_pieces: Callable[[BaseGeometry], list[Piece]] | None = None,
) -> PowiatSearch:
    """Search one powiat. Needs saved `prg`, `osm_power` and `gdos` snapshots. Does not write to the DB.

    DSO capacity and the PSE lists are used when a good snapshot exists (`grid_capacity.py`).

    The layers come from `layers.py`, which a single-parcel check shares. The powiat's flood zones (`isok`, 1%
    and 0.2%), mining areas (`midas`), residential buildings (`bdot10k`) and RU plans (`ru`: MPZP outlines and
    plan ogólny zones) are downloaded now, like the parcels. A failed download fails the search: without them
    the flood, mining and housing filters would silently not apply and zoning would read "unknown", and the
    nightly planner retries the powiat later. KIMPZP is asked per kept site; a gmina server that does not
    answer leaves that point without a plan.

    The RU requests have a budget (`Settings.ru_budget_s`, never beyond `not_after`): when the service is
    slow or down the search carries on without the RU layers and zoning reads "unknown". With `not_after` the
    search raises `SearchDeadlineError` between steps once that time has passed; it has written nothing then.

    `neighbour_pieces(area)` gives the neighbours' stored clusters at the border (`joined_sites.free_pieces`).
    With it and `search.join_across_powiats`, land on both sides of the border becomes one site.
    """
    started = time.monotonic()
    settings = settings or get_settings()
    if settings.contact_email.endswith(".invalid"):
        raise ValueError("set DCLH_CONTACT_EMAIL first (it goes into the User-Agent)")
    make_room(settings)

    def should_stop() -> bool:
        return not_after is not None and datetime.now(UTC) >= not_after

    sampling_failed = threading.Event()  # set when KIMPZP or KIUG failed: the other one stops too

    def stop_sampling() -> None:
        # KIMPZP and KIUG take up to two hours. Stopping between points, not only before them, lets a late
        # night end the work it has; the answers are in the response cache, so the next night resumes there.
        if sampling_failed.is_set():
            raise SamplingAbortedError("the other sampler failed")
        if should_stop():
            raise SearchDeadlineError("KIMPZP and KIUG sampling")

    config = load_sources()
    cfg = load_scoring()
    store = SnapshotStore(settings.raw_dir)

    static = load_static_layers(settings, config, cfg, store)
    unit = powiat_unit(static, teryt)
    area = unit.geometry
    industrial = load_industrial(static, area)
    if should_stop():
        raise SearchDeadlineError("area layers")
    ru_seconds = settings.ru_budget_s
    if not_after is not None:
        ru_seconds = min(ru_seconds, max(0.0, (not_after - datetime.now(UTC)).total_seconds()))
    ru_budget = RuBudget(ru_seconds, settings.ru_max_consecutive_failures, should_stop=should_stop)
    timer = _StepTimer()

    cache = ResponseCache(settings.data_dir / "http-cache", SEARCH_CACHE_TTL)
    with PoliteClient(
        user_agent=settings.user_agent,
        rate_limit_per_s=config.defaults.rate_limit_per_s,
        timeout_s=config.defaults.timeout_s,
        retries=2,
        cache=cache,
    ) as client:
        area_layers = load_area_layers(
            client,
            config,
            store,
            tuple(area.bounds),
            teryt,
            powiat_area=area,
            reporter=timer,
            strict=True,
            ru_budget=ru_budget,
            ru_area=area,
        )
        route = _route_layers(static, area_layers, area)
        if ru_budget.exhausted:
            log.warning("powiat %s searched without RU zoning: %s", teryt, ru_budget.report())
        if should_stop():
            raise SearchDeadlineError("parcels")

        def fetch_parcels(tiles):  # type: ignore[no-untyped-def]
            connector = EgibConnector(config.get("egib"), bboxes=tiles)
            return connector.parse(connector.fetch(client, store))

        samplers = point_samplers(cfg, client, config, store, stop_sampling)
        result = run_search(
            area,
            build_site_layers(static, area_layers, industrial, route),
            cfg,
            fetch_parcels,
            parcels_as_of=None,
            sample_zoning=samplers.zoning,
            sample_soil=samplers.soil,
            should_stop=should_stop,
            profiles=load_profiles(),
            abort_sampling=sampling_failed.set,
            areas_before=powiats_before(static, unit),
            powiat=str(unit["teryt"]) if cfg.search.join_across_powiats else None,
        )
        if result.border_pieces and neighbour_pieces is not None:
            step = time.monotonic()

            def load_neighbour(code: str, land: BaseGeometry) -> AreaLayers:
                if should_stop():
                    raise SearchDeadlineError("sites across the powiat border")
                around = land.buffer(check_buffer_m(cfg))
                window = tuple(around.bounds)
                other = powiat_unit(static, code).geometry
                return load_area_layers(
                    client,
                    config,
                    store,
                    window,
                    code,
                    powiat_area=other,
                    strict=True,
                    clip=window,
                    ru_budget=ru_budget,
                    ru_area=around.intersection(other),
                )

            joined = join_pieces(
                result.border_pieces,
                neighbour_pieces(area),
                max_ha=cfg.target.large_site_split_ha,
                mw_per_ha=cfg.target.mw_per_ha,
            )
            result.scored.extend(
                score_joined(joined, str(unit["teryt"]), static, area_layers, load_neighbour, cfg)
            )
            result.report.seconds["joined"] = time.monotonic() - step
    result.report.seconds.update(timer.seconds)
    return PowiatSearch(
        teryt=str(unit["teryt"]),
        name=str(unit["name"]),
        result=result,
        scored_at=datetime.now(UTC),
        seconds=time.monotonic() - started,
        cache_hits=cache.hits,
        cache_misses=cache.misses,
        ru=ru_budget.report(),
    )


@dataclass(frozen=True)
class PointSamplers:
    zoning: ZoningSampler | None
    soil: SoilSampler | None


def point_samplers(
    cfg: ScoringConfig,
    client: PoliteClient,
    config: SourcesConfig,
    store: SnapshotStore,
    before_request: Callable[[], None],
) -> PointSamplers:
    """The KIMPZP and KIUG samplers a search uses. With `search.sampling: deferred` there are none: the search
    stops at level 1 and the `deepen` job asks about the qualifying sites later (PLAN.md, "Search funnel")."""
    if cfg.search.sampling == "deferred":
        return PointSamplers(None, None)
    return PointSamplers(
        zoning_sampler(client, config, store, before_request),
        soil_sampler(client, config, store, cfg, before_request),
    )


def _route_layers(static: StaticLayers, area: AreaLayers, powiat: BaseGeometry) -> RouteLayers | None:
    """Layers of the cable route proxy; None when they cannot be built, so its fact stays missing."""
    try:
        return build_route_layers(static, area, powiat)
    except Exception:
        log.exception("route corridor layers could not be read; the fact stays missing")
        return None


def record_attempt(
    session: Session,
    teryt: str,
    *,
    ok: bool,
    at: datetime,
    sites: int | None = None,
    seconds: float | None = None,
    error: str | None = None,
) -> None:
    row = session.get(SearchRunRow, teryt) or SearchRunRow(teryt=teryt, last_ok_at=None)
    row.last_attempt_at = at
    row.status = "ok" if ok else "failed"
    row.sites, row.seconds, row.error = sites, seconds, error
    if ok:
        row.last_ok_at = at
    session.merge(row)


def pick_powiats(
    teryts: Sequence[str],
    last_attempt: Mapping[str, datetime],
    limit: int,
    priority: Sequence[str] = (),
    searched_ok: AbstractSet[str] = frozenset(),
    ru_partial: AbstractSet[str] = frozenset(),
    prospect: Mapping[str, float] | None = None,
) -> list[str]:
    """The `limit` powiats attempted longest ago; never-attempted ones first, best `prospect` score
    first (level 0 of the funnel, `powiat_prospects`), then by code (stable). Without scores: by code.

    Priority powiats that have not had a successful search yet go before everything else, best `prospect`
    score first (ties and no scores: in the order given). Once one has a successful search it joins the normal
    rotation, so it does not hold a slot every night.

    `ru_partial` are powiats whose last search ran out of RU budget: the pages it did get are in the response
    cache, so another search finishes the zoning at little cost. Up to half of the slots (at least one) go to
    them, longest attempted first, so RU coverage grows night by night while the rest of the slots still
    rotate through the other powiats. Without this a powiat waited for its next turn in the rotation, a
    month or more, and never caught up. Among unsearched priority powiats every third slot is a catch-up: a
    night finishes 2-8 of the slots, so behind a long priority list (101 on 22.12.2026) none got a turn.
    """
    score = prospect or {}
    urgent = sorted(
        (t for t in dict.fromkeys(priority) if t in teryts and t not in searched_ok),
        key=lambda t: -score.get(t, 0.0),  # sorted() is stable, so ties keep the order given
    )
    rest = sorted(
        (t for t in set(teryts) if t not in urgent),
        key=lambda t: (t in last_attempt, last_attempt.get(t, EPOCH), -score.get(t, 0.0), t),
    )
    catch_up = [t for t in rest if t in ru_partial][: max(1, limit // 2)]
    rest = [t for t in rest if t not in catch_up]
    head: list[str] = []
    while urgent and catch_up:
        head += [*urgent[:2], catch_up.pop(0)]
        urgent = urgent[2:]
    return (head + urgent + catch_up + rest)[:limit]


_PROSPECTS = text(
    """
    SELECT p.teryt,
        (SELECT count(*) FROM substations s WHERE s.cls = 'NODE_220_400' AND s.station_class = 'operator_gpz'
            AND ST_DWithin(p.geom, s.geom, :node_m)) AS nodes,
        (SELECT count(*) FROM substations s WHERE s.cls = 'GPZ_110_SN' AND s.station_class = 'operator_gpz'
            AND ST_Intersects(p.geom, s.geom)) AS gpz,
        (SELECT count(*) FROM substations s WHERE s.cls <> 'NODE_220_400' AND s.station_class = 'customer'
            AND ST_Intersects(p.geom, s.geom)) AS brownfield
    FROM admin_units p WHERE p.level = 'powiat'
    """
)


def powiat_prospects(session: Session) -> dict[str, float]:
    """Level 0 of the search funnel (PLAN.md F0): a grid-prospect score per powiat.

    From substations already stored: PSE 220/400 kV operator nodes in or within `queue.node_km` of the powiat,
    operator 110 kV GPZs inside it and customer-owned 110 kV stations inside it (powered brownfield
    candidates), each count capped and weighted from `config/scoring.yaml` (`queue:`, unverified). One query.
    It only orders the queue; it says nothing about a site.
    """
    q = load_scoring().queue
    rows = session.execute(_PROSPECTS, {"node_m": q.node_km * 1000.0}).all()
    return {
        str(t): q.node_weight * min(int(n), q.node_cap)
        + q.gpz_weight * min(int(g), q.gpz_cap)
        + q.brownfield_weight * min(int(b), q.brownfield_cap)
        for t, n, g, b in rows
    }


RU_PARTIAL_NOTE = "RU incomplete"  # prefix of `search_runs.error` on an ok search whose RU budget ran out


def ru_partial_powiats(runs: Iterable[tuple[str, str | None]]) -> set[str]:
    """The teryts among `(teryt, error)` rows whose last search is marked RU-incomplete."""
    return {t for t, error in runs if error is not None and error.startswith(RU_PARTIAL_NOTE)}


# The AOI follows the OSM Vistula and the powiats follow PRG; the two lines differ by tens of metres, so 26
# powiats east of the river overlap the AOI by 0.01-0.6% of their area. The smallest real overlap is 7.3%
# (oświęcimski, 19.12.2026). Searching the slivers cost 4.1 h of the night of 18/19.12.2026.
AOI_MIN_SHARE = 0.01


def powiats_outside_aoi(session: Session) -> set[str]:
    """Powiats with under `AOI_MIN_SHARE` of their area in the stored AOI (brief 2.1), e.g. east of Wisła.

    A powiat the river cuts through counts as inside; one that only touches the AOI, or overlaps it by a
    sliver where the river line and the PRG border disagree, counts as outside. Read from the `aoi` table,
    which the owner can edit, so no list of codes is kept anywhere. With no AOI loaded nothing is outside:
    the planner then searches every powiat, as before the AOI existed.
    """
    rows = session.execute(
        text(
            """
            SELECT p.teryt FROM admin_units p
            WHERE p.level = 'powiat' AND EXISTS (SELECT 1 FROM aoi)
              AND COALESCE(
                (SELECT sum(ST_Area(ST_Intersection(p.geom, a.geom)))
                 FROM aoi a WHERE ST_Intersects(p.geom, a.geom)),
                0
              ) < :share * ST_Area(p.geom)
            """
        ),
        {"share": AOI_MIN_SHARE},
    )
    return {str(t) for t in rows.scalars()}


_OUTSIDE_AOI_EXCLUSION = {
    "key": OUTSIDE_AOI_KEY,
    "mode": "exclude",
    "reason_pl": "poza obszarem poszukiwań: powiat leży poza obszarem zainteresowania (na wschód od Wisły)",
    "penalty_points": 0.0,
}


def hide_sites_outside_aoi(session: Session, outside: Collection[str]) -> int:
    """Mark stored sites in `outside` powiats as excluded, with the reason on the site card. Returns how many.

    They were found before the planner skipped those powiats. They stay in the database (an owner who widens
    the AOI gets them back with the next search of the powiat), but leave the lists, rankings and MCP answers.
    Sites already excluded for another reason are left as they are, so a second run changes nothing. Rows
    another transaction holds (a backfill writing sites) are skipped, not waited for, and hidden next time: on
    19.12.2026 waiting on them ended in a deadlock.
    """
    if not outside:
        return 0
    result = session.execute(
        text(
            """
            UPDATE sites SET excluded = true,
                detail = jsonb_set(
                    detail, '{score,exclusions}',
                    COALESCE(detail #> '{score,exclusions}', '[]'::jsonb)
                        || jsonb_build_array(CAST(:reason AS jsonb))
                )
            WHERE site_id IN (
                SELECT site_id FROM sites WHERE powiat = ANY(:outside) AND NOT excluded
                ORDER BY site_id FOR UPDATE SKIP LOCKED
            )
            """
        ),
        {"outside": sorted(outside), "reason": json.dumps(_OUTSIDE_AOI_EXCLUSION, ensure_ascii=False)},
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def merge_priority(from_payload: Sequence[object], saved: Sequence[str]) -> list[str]:
    """The planner's priority list: the cron payload's codes first, then the ones saved in the Powiaty tab."""
    return list(dict.fromkeys([*(str(t) for t in from_payload), *saved]))


def next_window_end(now: datetime, hour: int) -> datetime:
    """The next local `hour`:00 (Warsaw) after `now`, in UTC. Used as the deadline of a nightly run."""
    local = now.astimezone(WARSAW)
    end = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    if end <= local:
        end += timedelta(days=1)
    return end.astimezone(UTC)


def not_after_of(payload: Mapping[str, Any]) -> datetime | None:
    """A job's `not_after` deadline, or None for a job without one."""
    not_after = payload.get("not_after")
    return None if not_after is None else datetime.fromisoformat(str(not_after))


def window_closed(payload: Mapping[str, Any], now: datetime) -> bool:
    """True when a job's `not_after` deadline has passed. A job without one always runs."""
    deadline = not_after_of(payload)
    return deadline is not None and now >= deadline


# A powiat is not started when less than this share of its usual search time is left in the window.
MIN_SHARE_OF_USUAL_TIME = 0.5


def expected_seconds(session: Session, teryt: str) -> float | None:
    """How long a search of this powiat usually takes: its last success, else the median of all successes.

    None when no search has succeeded yet. Past runs that were slowed by a dead service make this long, which
    only makes the guard `too_late_to_start` careful.
    """
    rows = session.execute(
        select(SearchRunRow.teryt, SearchRunRow.seconds).where(
            SearchRunRow.status == "ok", SearchRunRow.seconds.is_not(None)
        )
    ).all()
    seconds = {str(t): float(sec) for t, sec in rows if sec is not None}
    if teryt in seconds:
        return seconds[teryt]
    return statistics.median(seconds.values()) if seconds else None


def too_late_to_start(payload: Mapping[str, Any], now: datetime, expected_s: float | None) -> bool:
    """True when the window has clearly too little time left for a search of this length.

    A search started with a fraction of the usual time left would end at the deadline with the same work
    half done (the sampling answers are cached, but each start still downloads and clusters the powiat).
    Without a deadline or without history nothing is judged "too late".
    """
    deadline = not_after_of(payload)
    if deadline is None or expected_s is None:
        return False
    return (deadline - now).total_seconds() < MIN_SHARE_OF_USUAL_TIME * expected_s


def powiats_from_prg(snapshot: Snapshot) -> list[str]:
    admin = PrgConnector(load_sources().get("prg")).parse(snapshot)
    return sorted({str(t) for t in admin.loc[admin["level"] == "powiat", "teryt"]})


def queued_powiats(session: Session) -> set[str]:
    """Powiats that already have a search job waiting or running, so the planner doesn't queue them twice."""
    rows = session.scalars(
        select(JobRow.payload).where(JobRow.kind == "search", JobRow.status.in_(("pending", "running")))
    )
    return {str(p.get("powiat")) for p in rows}
