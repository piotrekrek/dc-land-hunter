"""Data coverage: the share of kept sites whose score items have data, per voivodeship, powiat or gmina.

A site belongs to the area holding its representative point (`ST_PointOnSurface`), the same point the search
uses to keep a parcel. Areas with no kept site are left out: there is nothing to cover.

The queries scan every kept site (1-2 minutes on production, 10.12.2026), and every map page load asks for
two levels to fill its area filters. So the raw rows are kept in memory for `CACHE_TTL_S` per level, and
concurrent requests for the same level wait for one query instead of each starting their own (a few reloads
used to pile up a dozen full scans and starve the database). Once loaded, a level is never waited for again:
stale rows are served while one background refresh reloads them, and `warm_cache` loads the two filter levels
at start-up. Sites change only with a search, so a few minutes' lag is fine.
"""

from __future__ import annotations

import functools
import json
import logging
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from dclh_api.deps import db_session
from dclh_api.schemas import CoverageArea, CoverageOut, StationClassShare
from dclh_api.security import current_user
from dclh_pipeline.db import get_engine

router = APIRouter(tags=["coverage"], dependencies=[Depends(current_user)])

# API level -> `admin_units.level`
LEVELS: dict[str, str] = {"wojewodztwo": "voivodeship", "powiat": "powiat", "gmina": "gmina"}
# The score items the view tracks, by their key in score.items[]; the labels live in the web app.
TRACKED_ITEMS = (
    "zoning",
    "pen_soil_iii",
    "bonus_psi",
    "grid_headroom",
    "pen_mineral_deposit",
    "plan_ogolny",
    "rcn",
)
ItemKey = Literal[
    "all", "zoning", "pen_soil_iii", "bonus_psi", "grid_headroom", "pen_mineral_deposit", "plan_ogolny", "rcn"
]
# `rcn` is not a score item either: it is the count of imported RCN land transactions inside the area. An
# area counts as covered (all its sites) from this many; fewer is "słabe dane" (weak data).
RCN_ITEM = "rcn"
RCN_MIN_TRANSACTIONS = 20
# `plan_ogolny` is not a score item: it is the planning path (OUZ, plan act) the Rejestr Urbanistyczny gave
# a site, so it is counted from the site's features and stays out of "all".
PLAN_ITEM = "plan_ogolny"
# Metres in EPSG:2180: invisible at gmina scale, and it keeps the response small.
SIMPLIFY_M = 20
# How long the rows of one level stay in memory (one uvicorn process, see infra/docker-compose.yml).
CACHE_TTL_S = 15 * 60

_SITE_COUNTS = text(
    """
    SELECT a.teryt, a.name, count(*) AS sites
    FROM sites s
    JOIN admin_units a ON a.level = :level AND ST_Covers(a.geom, ST_PointOnSurface(s.geom))
    WHERE NOT s.excluded AND s.kind = 'standard'
    GROUP BY a.teryt, a.name
    """
)

# One row per area and item key. A site without items gives one row with a NULL key, which is skipped later.
_ITEM_COUNTS = text(
    """
    SELECT a.teryt, it->>'key' AS key,
           count(DISTINCT s.site_id) FILTER (WHERE it->>'confidence' <> 'missing') AS with_data,
           count(it) AS entries,
           count(it) FILTER (WHERE it->>'confidence' <> 'missing') AS known
    FROM sites s
    JOIN admin_units a ON a.level = :level AND ST_Covers(a.geom, ST_PointOnSurface(s.geom))
    LEFT JOIN LATERAL jsonb_array_elements(s.detail->'score'->'items') AS it ON true
    WHERE NOT s.excluded AND s.kind = 'standard'
    GROUP BY a.teryt, it->>'key'
    """
)

# One voivodeship per station (a point on a shared border is counted once), as in the pipeline's counts.
_STATION_CLASSES = text(
    """
    SELECT v.teryt, v.name, s.station_class, count(*) AS n
    FROM substations s
    JOIN LATERAL (
        SELECT a.teryt, a.name FROM admin_units a
        WHERE a.level = 'voivodeship' AND ST_Covers(a.geom, s.geom)
        ORDER BY a.teryt LIMIT 1
    ) v ON true
    WHERE s.cls = 'GPZ_110_SN'
    GROUP BY v.teryt, v.name, s.station_class
    """
)

_PLAN_COUNTS = text(
    """
    SELECT a.teryt,
           count(*) FILTER (
               WHERE jsonb_typeof(s.detail->'features'->'planning_path') = 'object') AS with_data
    FROM sites s
    JOIN admin_units a ON a.level = :level AND ST_Covers(a.geom, ST_PointOnSurface(s.geom))
    WHERE NOT s.excluded AND s.kind = 'standard'
    GROUP BY a.teryt
    """
)

_RCN_COUNTS = text(
    """
    SELECT a.teryt, count(*) AS n
    FROM land_transactions t
    JOIN admin_units a ON a.level = :level AND ST_Covers(a.geom, t.geom)
    GROUP BY a.teryt
    """
)

_GEOMETRY = text(
    """
    SELECT teryt,
           ST_AsGeoJSON(ST_Transform(ST_SimplifyPreserveTopology(geom, :tolerance), 4326), 5) AS geojson
    FROM admin_units
    WHERE level = :level AND teryt = ANY(:teryts)
    """
)


def _unavailable() -> HTTPException:
    return HTTPException(503, "Baza danych jest niedostępna.")


def _share(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def build_station_classes(rows: Sequence[Mapping[str, Any]]) -> list[StationClassShare]:
    """Pure assembly of the per-class counts into one row per voivodeship."""
    by_area: dict[str, dict[str, Any]] = {}
    for row in rows:
        area = by_area.setdefault(
            row["teryt"],
            {
                "teryt": row["teryt"],
                "name": row["name"],
                "operator_gpz": 0,
                "generator": 0,
                "customer": 0,
                "unknown": 0,
            },
        )
        if row["station_class"] in ("operator_gpz", "generator", "customer", "unknown"):
            area[row["station_class"]] += row["n"]
    out: list[StationClassShare] = []
    for teryt in sorted(by_area):
        area = by_area[teryt]
        total = area["operator_gpz"] + area["generator"] + area["customer"] + area["unknown"]
        out.append(StationClassShare(**area, unknown_share=_share(area["unknown"], total)))
    return out


def build_areas(
    site_rows: Sequence[Mapping[str, Any]],
    item_rows: Sequence[Mapping[str, Any]],
    item: str,
    geometries: Mapping[str, dict[str, Any]] | None = None,
    plan_rows: Sequence[Mapping[str, Any]] = (),
    rcn_rows: Sequence[Mapping[str, Any]] = (),
) -> list[CoverageArea]:
    """Pure assembly from the two aggregate queries; `item` picks the headline share (see CoverageArea)."""
    known_total: dict[str, int] = defaultdict(int)
    entry_total: dict[str, int] = defaultdict(int)
    with_data: dict[tuple[str, str], int] = {}
    for row in item_rows:
        if row["key"] is None:
            continue
        known_total[row["teryt"]] += row["known"]
        entry_total[row["teryt"]] += row["entries"]
        with_data[(row["teryt"], row["key"])] = row["with_data"]
    for row in plan_rows:
        with_data[(row["teryt"], PLAN_ITEM)] = row["with_data"]
    rcn_count = {row["teryt"]: row["n"] for row in rcn_rows}

    areas: list[CoverageArea] = []
    for row in sorted(site_rows, key=lambda r: r["teryt"]):
        teryt, sites = row["teryt"], row["sites"]
        with_data[(teryt, RCN_ITEM)] = sites if rcn_count.get(teryt, 0) >= RCN_MIN_TRANSACTIONS else 0
        by_item = {key: _share(with_data.get((teryt, key), 0), sites) for key in TRACKED_ITEMS}
        if item == "all":
            done, total = known_total[teryt], entry_total[teryt]
        else:
            done, total = with_data.get((teryt, item), 0), sites
        areas.append(
            CoverageArea(
                teryt=teryt,
                name=row["name"],
                sites=sites,
                with_data=done,
                total=total,
                share=_share(done, total),
                by_item=by_item,
                geometry=(geometries or {}).get(teryt),
                rcn_count=rcn_count.get(teryt, 0),
                rcn_weak=rcn_count.get(teryt, 0) < RCN_MIN_TRANSACTIONS,
            )
        )
    return areas


@dataclass(frozen=True)
class CoverageRows:
    """What the database gives for one level. `item` only changes the assembly, so it is not in the key."""

    site_rows: list[dict[str, Any]]
    item_rows: list[dict[str, Any]]
    station_rows: list[dict[str, Any]]
    plan_rows: list[dict[str, Any]]
    rcn_rows: list[dict[str, Any]]
    geometries: dict[str, dict[str, Any]] | None


CacheKey = tuple[str, bool]  # (admin_units.level, include_geometry)
_cache: dict[CacheKey, tuple[float, CoverageRows]] = {}
_locks: dict[CacheKey, threading.Lock] = {}
_locks_guard = threading.Lock()
_refreshing: set[CacheKey] = set()
log = logging.getLogger(__name__)


def clear_cache() -> None:
    """Forget every cached level (tests, and nothing else, need this)."""
    _cache.clear()


def _lock_for(key: CacheKey) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def _start_thread(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, name="coverage-refresh", daemon=True).start()


def cached_rows(
    key: CacheKey,
    load: Callable[[], CoverageRows],
    *,
    refresh: Callable[[], CoverageRows] | None = None,
    now: Callable[[], float] = time.monotonic,
    spawn: Callable[[Callable[[], None]], None] = _start_thread,
) -> CoverageRows:
    """The rows for `key` from memory; only a level never loaded makes the caller wait.

    Fresh rows are returned as they are. Stale rows are returned too, and `refresh` (which opens its own
    session: the request's closes when it answers) reloads them in the background, one refresh per key at a
    time. Without cached rows one caller runs `load` and concurrent callers wait for it. A failed load is not
    cached: the exception goes to the caller (or the log, for a refresh) and the next request tries again.
    """
    hit = _cache.get(key)
    if hit is not None and now() - hit[0] < CACHE_TTL_S:
        return hit[1]
    if hit is not None and refresh is not None:
        with _locks_guard:
            start = key not in _refreshing
            _refreshing.add(key)
        if start:
            spawn(lambda: _refresh(key, refresh, now))
        return hit[1]
    with _lock_for(key):
        hit = _cache.get(key)  # loaded by the request this one waited for
        if hit is not None and now() - hit[0] < CACHE_TTL_S:
            return hit[1]
        rows = load()
        _cache[key] = (now(), rows)
        return rows


def _refresh(key: CacheKey, load: Callable[[], CoverageRows], now: Callable[[], float]) -> None:
    try:
        with _lock_for(key):
            rows = load()
            _cache[key] = (now(), rows)
    except Exception:  # a background thread: nobody else would see it
        log.exception("coverage refresh failed for %s; the stale rows stay", key)
    finally:
        with _locks_guard:
            _refreshing.discard(key)


def _load_rows_own_session(db_level: str, include_geometry: bool) -> CoverageRows:
    session = sessionmaker(bind=get_engine(), expire_on_commit=False)()
    try:
        return _load_rows(session, db_level, include_geometry)
    finally:
        session.close()


def warm_cache() -> None:
    """Load the two levels every map page asks for (its area filters), so the first visitor does not wait.

    Runs in a background thread at API start-up when `DCLH_COVERAGE_WARM=1` (set in infra/docker-compose.yml;
    tests leave it off, since they seed their own data after the app starts).
    """
    for db_level in ("voivodeship", "powiat"):
        try:
            cached_rows((db_level, False), functools.partial(_load_rows_own_session, db_level, False))
        except Exception:
            log.exception("coverage warm-up failed for %s", db_level)


def _load_rows(session: Session, db_level: str, include_geometry: bool) -> CoverageRows:
    params: dict[str, Any] = {"level": db_level}
    site_rows = [dict(r) for r in session.execute(_SITE_COUNTS, params).mappings()]
    item_rows = [dict(r) for r in session.execute(_ITEM_COUNTS, params).mappings()]
    station_rows = [dict(r) for r in session.execute(_STATION_CLASSES).mappings()]
    plan_rows = [dict(r) for r in session.execute(_PLAN_COUNTS, params).mappings()]
    rcn_rows = [dict(r) for r in session.execute(_RCN_COUNTS, params).mappings()]
    geometries: dict[str, dict[str, Any]] | None = None
    if include_geometry and site_rows:
        shapes = session.execute(
            _GEOMETRY,
            {**params, "tolerance": SIMPLIFY_M, "teryts": [r["teryt"] for r in site_rows]},
        ).mappings()
        geometries = {r["teryt"]: json.loads(r["geojson"]) for r in shapes}
    return CoverageRows(site_rows, item_rows, station_rows, plan_rows, rcn_rows, geometries)


@router.get("/coverage", response_model=CoverageOut)
def get_coverage(
    session: Annotated[Session, Depends(db_session)],
    level: Annotated[Literal["wojewodztwo", "powiat", "gmina"], Query()] = "powiat",
    item: Annotated[ItemKey, Query()] = "all",
    include_geometry: bool = False,
) -> CoverageOut:
    db_level = LEVELS[level]
    try:
        rows = cached_rows(
            (db_level, include_geometry),
            lambda: _load_rows(session, db_level, include_geometry),
            refresh=lambda: _load_rows_own_session(db_level, include_geometry),
        )
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return CoverageOut(
        level=level,
        item=item,
        areas=build_areas(
            rows.site_rows, rows.item_rows, item, rows.geometries, rows.plan_rows, rows.rcn_rows
        ),
        station_classes=build_station_classes(rows.station_rows),
    )
