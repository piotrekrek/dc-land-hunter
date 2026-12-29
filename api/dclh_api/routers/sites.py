"""Ranked candidate sites: the list (filters, sort, pages) and the site card (brief sections 8.1, 6)."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi import Path as PathParam
from shapely import wkb
from sqlalchemy import RowMapping, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from dclh_api.deps import db_session
from dclh_api.pagination import CursorError, decode_cursor, encode_cursor
from dclh_api.prices import site_prices
from dclh_api.routers.feedback import build_snapshot, insert_feedback, list_for_site, open_summary
from dclh_api.schemas import (
    AskingPriceBody,
    FactOut,
    FeedbackBody,
    FeedbackOut,
    GridBadgeLabel,
    Level2Out,
    NearbyGridOut,
    PowerEvidenceBody,
    PowerEvidenceOut,
    ProjectBody,
    ProjectState,
    PublishedGpzOut,
    SiteDetail,
    SiteGroups,
    SiteMapOut,
    SitePrices,
    SitesPage,
    SiteSummary,
    WatchState,
)
from dclh_api.security import current_user
from dclh_pipeline.check_job import build_client
from dclh_pipeline.check_sheet import build_sheet
from dclh_pipeline.config import ScoringConfig, load_scoring
from dclh_pipeline.db.models import UserRow
from dclh_pipeline.deepen import fresh_site_ids
from dclh_pipeline.jobs import DEEPEN_SITE, enqueue
from dclh_pipeline.model.gpz_text import published_gpz_text
from dclh_pipeline.orthophoto import OrthophotoUnavailable, fetch_orthophoto, request_for_sheet
from dclh_pipeline.scoring.engine import project_capacity, with_current_wording
from dclh_pipeline.scoring.level2 import depth_of
from dclh_pipeline.settings import get_settings

router = APIRouter(tags=["sites"], dependencies=[Depends(current_user)])
logger = logging.getLogger(__name__)

# Whitelisted ORDER BY columns: the query string never reaches SQL.
SORT_COLUMNS: dict[str, str] = {
    "score": "score",
    "upside": "upside_score",
    "completeness": "completeness",
    "area": "area_ha",
    "mw": "estimated_mw",
}

_SUMMARY_COLUMNS = """
    site_id, zone_id, area_ha, estimated_mw, score, upside_score, completeness, excluded, grid_badge,
    large_campus, split_suggested, flags, scored_at, detail,
    ST_X(ST_Transform(ST_PointOnSurface(geom), 4326)) AS lon,
    ST_Y(ST_Transform(ST_PointOnSurface(geom), 4326)) AS lat
"""

# The investor profile categories (sites only; parcel checks keep theirs inside `profiles`).
_VERDICT_COLUMNS = "verdict_built, verdict_container, verdict_pse100"

# What the place join needs from `sites`: the powiat code and the representative point.
# Parcel checks have neither, so they do not select it.
_PLACE_SOURCE = "powiat AS powiat_teryt, ST_PointOnSurface(geom) AS pt"

# Place names for rows already narrowed to one page (alias `p`: `powiat_teryt` and the point `pt`).
# The powiat and voivodeship come from the site's powiat code (the search keeps a parcel by its representative
# point, so it is the point's powiat); only the gmina needs the spatial join, the same one coverage.py uses.
_PLACE_COLUMNS = "g.name AS gmina, pw.name AS powiat, v.name AS voivodeship"
_PLACE_JOINS = """
    LEFT JOIN admin_units g ON g.level = 'gmina' AND ST_Covers(g.geom, p.pt)
    LEFT JOIN admin_units pw ON pw.level = 'powiat' AND pw.teryt = p.powiat_teryt
    LEFT JOIN admin_units v ON v.level = 'voivodeship' AND v.teryt = left(p.powiat_teryt, 2)
"""


# Metres of margin around the site in the card's map block and its orthophoto.
MAP_MARGIN_M = 200.0


def _parse_bbox(raw: str) -> tuple[float, float, float, float]:
    """`west,south,east,north` in degrees; anything else is a 422 rather than an empty list."""
    try:
        west, south, east, north = (float(part) for part in raw.split(","))
    except ValueError:
        raise HTTPException(422, "Obszar (bbox) ma postać: zachód,południe,wschód,północ.") from None
    in_range = -180 <= west < east <= 180 and -90 <= south < north <= 90
    if not in_range:
        raise HTTPException(422, "Obszar (bbox) jest poza zakresem lub ma odwrócone krawędzie.")
    return west, south, east, north


def _unavailable() -> HTTPException:
    return HTTPException(503, "Baza danych jest niedostępna.")


SiteGroup = Literal["promising", "manual", "red"]


def _promising_sql(profile: Literal["built", "container", "pse100"] | None) -> str:
    # `profile` is a Literal, so the column names never come from the query string.
    columns = [f"verdict_{profile}"] if profile else ["verdict_built", "verdict_container"]
    return " OR ".join(f"{c} IN ('green', 'yellow')" for c in columns)


def _group_sql(profile: Literal["built", "container", "pse100"] | None) -> str:
    """SQL for a site's group in the profile: green and yellow together are the sites worth a call.

    Without a profile the better of the two data-centre verdicts counts, so a site is rejected only when both
    reject it. A site stored before profiles existed has no verdict: nobody has judged it, so it is "manual".
    """
    columns = [f"verdict_{profile}"] if profile else ["verdict_built", "verdict_container"]
    red = " AND ".join(f"{c} = 'red'" for c in columns)
    return f"CASE WHEN {_promising_sql(profile)} THEN 'promising' WHEN {red} THEN 'red' ELSE 'manual' END"


@dataclass(frozen=True)
class SiteFilter:
    """The filters the list and the map tiles share, as SQL: both must show the same sites."""

    where: str  # every filter except the group, so the group counts can ignore it
    group_sql: str
    promising_sql: str
    group: SiteGroup | None
    params: dict[str, Any]

    @property
    def where_group(self) -> str:
        # Spelled out, not `CASE ... = 'promising'`: only then can the verdict indexes find these few hundred
        # sites among 100k. The CASE read thousands of rows for the first list page
        # and the whole table for a wide tile.
        if self.group == "promising":
            return f"{self.where} AND ({self.promising_sql})"
        return f"{self.where} AND {self.group_sql} = '{self.group}'" if self.group else self.where


def site_filter(
    min_mw: Annotated[float, Query(ge=0)] = 0,
    min_ha: Annotated[float, Query(ge=0)] = 0,
    include_excluded: bool = False,
    powiat: Annotated[str | None, Query(pattern=r"^\d{4}$")] = None,
    voivodeship: Annotated[str | None, Query(pattern=r"^\d{2}$")] = None,
    profile: Annotated[Literal["built", "container", "pse100"] | None, Query()] = None,
    group: Annotated[
        SiteGroup | None,
        Query(description="promising = green or yellow; without a profile, in either DC profile"),
    ] = None,
    grid_badge: GridBadgeLabel | None = None,
    large_campus: Annotated[bool, Query(description="Only sites flagged 'duży kampus'")] = False,
    split_suggested: Annotated[bool, Query(description="Only sites that should be split")] = False,
    frozen_gmina: Annotated[
        bool, Query(description="Only sites with no MPZP found in a gmina without a plan ogólny")
    ] = False,
    max_node_km: Annotated[
        float | None,
        Query(gt=0, le=200, description="Only sites with a 220/400 kV node within this many km"),
    ] = None,
) -> SiteFilter:
    # Small plots (`kind = 'small'`) get their own list later (PLAN.md, "Small plots with 60 MW grid").
    where = "WHERE kind = 'standard' AND estimated_mw >= :min_mw AND area_ha >= :min_ha"
    # Spelled out, not `(:flag OR NOT excluded)`: only a literal `NOT excluded` lets the planner use the
    # partial list indexes (migration 0017), and a prepared statement's generic plan would not see the flag.
    if not include_excluded:
        where += " AND NOT excluded"
    params: dict[str, Any] = {"min_mw": min_mw, "min_ha": min_ha}
    if powiat is not None:
        where += " AND powiat = :powiat"
        params["powiat"] = powiat
    if voivodeship is not None:
        where += " AND left(powiat, 2) = :voivodeship"
        params["voivodeship"] = voivodeship
    if grid_badge is not None:
        where += " AND grid_badge = :grid_badge"
        params["grid_badge"] = grid_badge
    if large_campus:
        where += " AND large_campus"
    if split_suggested:
        where += " AND split_suggested"
    if frozen_gmina:
        # Both profiles carry the same zoning check; `built` is always stored.
        where += """ AND profiles -> 'built' -> 'to_check' @> '[{"key": "zoning_frozen"}]'"""
    if max_node_km is not None:
        # The generated column (migration 0022) is NULL without the fact, so such sites drop out.
        where += " AND dist_node_km <= :max_node_km"
        params["max_node_km"] = max_node_km
    return SiteFilter(
        where=where,
        group_sql=_group_sql(profile),
        promising_sql=_promising_sql(profile),
        group=group,
        params=params,
    )


@router.get("/sites", response_model=SitesPage)
def list_sites(
    session: Annotated[Session, Depends(db_session)],
    chosen: Annotated[SiteFilter, Depends(site_filter)],
    sort: Annotated[Literal["score", "upside", "completeness", "area", "mw"], Query()] = "score",
    order: Annotated[Literal["asc", "desc"], Query()] = "desc",
    bbox: Annotated[str | None, Query(max_length=100, description="west,south,east,north, WGS84")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> SitesPage:
    in_view = ""
    params = dict(chosen.params)
    if bbox is not None:
        # A site is in view when its polygon touches the box; the box is densified before it is projected, so
        # its north and south edges follow the parallels in EPSG:2180 instead of cutting straight across.
        west, south, east, north = _parse_bbox(bbox)
        in_view = (
            " AND ST_Intersects(geom, ST_Transform(ST_Segmentize("
            "ST_MakeEnvelope(:bbox_w, :bbox_s, :bbox_e, :bbox_n, 4326), 0.01), 2180))"
        )
        params |= {"bbox_w": west, "bbox_s": south, "bbox_e": east, "bbox_n": north}
    where = chosen.where_group + in_view
    column = SORT_COLUMNS[sort]
    direction = "ASC" if order == "asc" else "DESC"
    # Keyset: the rows strictly after the cursor's row in this order; site_id (always ascending) breaks ties.
    # The count keeps the base filter, so `total` does not depend on the page.
    keyset = ""
    if cursor is not None:
        if offset:
            raise HTTPException(422, "Nie łącz kursora z przesunięciem (offset).")
        try:
            after = decode_cursor(cursor, sort, order)
        except CursorError as exc:
            raise HTTPException(422, str(exc)) from exc
        comparison = ">" if order == "asc" else "<"
        keyset = (
            f" AND ({column} {comparison} :cursor_value"
            f" OR ({column} = :cursor_value AND site_id > :cursor_site_id))"
        )
        params |= {"cursor_value": after.value, "cursor_site_id": after.site_id}
    try:
        # One pass counts every group; the total is the picked one's, or all of them.
        counted = session.execute(
            text(f"SELECT {chosen.group_sql} AS g, count(*) FROM sites {chosen.where}{in_view} GROUP BY 1"),
            params,
        )
        groups = SiteGroups(**{str(g): int(n) for g, n in counted})
        total = groups.total if chosen.group is None else getattr(groups, chosen.group)
        rows = session.execute(
            text(
                f"SELECT p.*, {_PLACE_COLUMNS} FROM ("
                f"SELECT {_SUMMARY_COLUMNS}, {_VERDICT_COLUMNS}, {_PLACE_SOURCE} FROM sites {where}{keyset} "
                f"ORDER BY {column} {direction}, site_id LIMIT :limit OFFSET :offset"
                f") p {_PLACE_JOINS} ORDER BY p.{column} {direction}, p.site_id"
            ),
            # One extra row tells whether a next page exists without a second count.
            {**params, "limit": limit + 1, "offset": offset},
        ).mappings()
        fetched = [dict(row) for row in rows]
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    page = fetched[:limit]
    next_cursor = None
    if len(fetched) > limit:
        last = page[-1]
        next_cursor = encode_cursor(sort, order, float(last[column]), last["site_id"])
    items = [_summary(row) for row in page]
    return SitesPage(
        total=total, groups=groups, offset=offset, limit=limit, items=items, next_cursor=next_cursor
    )


# Below this zoom a site is a few pixels wide, so the tile holds points; from it on, the outlines.
SITE_OUTLINE_ZOOM = 11
# More points than this in one tile would cover each other: they are counted on a grid of 8 x 8 cells instead.
MAX_TILE_POINTS = 800

# The tile, and where to look for its sites in EPSG:2180: the tile (with a margin for outlines that cross its
# edge) cut to a box around Poland, because EPSG:2180 is not defined far away from it. The edges are densified
# before they are projected: a parallel is a curve in EPSG:2180, and the box of its two ends would miss the
# sites in the middle.
_TILE_ENV = """
    WITH tile AS (SELECT ST_TileEnvelope(:z, :x, :y) AS g),
    env AS (
        SELECT g, ST_Transform(ST_Segmentize(ST_Intersection(
            ST_Expand(g, (ST_XMax(g) - ST_XMin(g)) / 64),
            ST_Transform(ST_MakeEnvelope(12, 47, 27, 57, 4326), 3857)
        ), 20000), 2180) AS area
        FROM tile
    )
"""

_TILE_OUTLINES = f"""{_TILE_ENV}
    SELECT ST_AsMVT(t, 'sites', 4096, 'geom') FROM (
        SELECT s.site_id, s.tone, ST_AsMVTGeom(ST_Transform(s.geom, 3857), env.g, 4096, 64, true) AS geom
        FROM env, (SELECT site_id, geom, {{tone}} AS tone FROM sites {{where}}) s
        WHERE s.geom && env.area
    ) t
"""

# Every site lands in exactly one tile of a zoom (half-open edges). A cell with one site still names it.
# `map_x`, `map_y`: the site's centroid in Web Mercator, stored (migration 0031). With the default filters the
# tile is read from `sites_map_ix` alone, never from the outlines: name only columns that index holds.
_TILE_POINTS = """
    WITH env AS (SELECT ST_TileEnvelope(:z, :x, :y) AS g),
    pts AS MATERIALIZED (
        SELECT site_id, area_ha, {tone} AS tone, map_x AS px, map_y AS py
        FROM sites {where}
          AND map_x >= ST_XMin(ST_TileEnvelope(:z, :x, :y)) AND map_x < ST_XMax(ST_TileEnvelope(:z, :x, :y))
          AND map_y >= ST_YMin(ST_TileEnvelope(:z, :x, :y)) AND map_y < ST_YMax(ST_TileEnvelope(:z, :x, :y))
    ),
    shown AS (
        SELECT site_id, area_ha, tone, 1 AS n, px, py
        FROM pts WHERE (SELECT count(*) FROM pts) <= :max_points
        UNION ALL
        SELECT CASE WHEN count(*) = 1 THEN min(site_id) END, sum(area_ha),
               CASE WHEN bool_or(tone = 'promising') THEN 'promising'
                    WHEN bool_or(tone = 'manual') THEN 'manual' ELSE 'red' END,
               count(*)::integer, avg(px), avg(py)
        FROM pts, env WHERE (SELECT count(*) FROM pts) > :max_points
        GROUP BY floor(8 * (px - ST_XMin(env.g)) / (ST_XMax(env.g) - ST_XMin(env.g))),
                 floor(8 * (py - ST_YMin(env.g)) / (ST_YMax(env.g) - ST_YMin(env.g)))
    )
    SELECT ST_AsMVT(t, 'site_points', 4096, 'geom') FROM (
        SELECT site_id, area_ha, tone, n,
               ST_AsMVTGeom(ST_SetSRID(ST_MakePoint(px, py), 3857), env.g, 4096, 0, false) AS geom
        FROM shown, env ORDER BY area_ha DESC
    ) t
"""


@router.get("/site-tiles/{z}/{x}/{y}", response_class=Response)
def site_tile(
    session: Annotated[Session, Depends(db_session)],
    chosen: Annotated[SiteFilter, Depends(site_filter)],
    z: Annotated[int, PathParam(ge=0, le=20)],
    x: Annotated[int, PathParam(ge=0)],
    y: Annotated[int, PathParam(ge=0)],
) -> Response:
    """The list's sites as a vector tile. Not from Martin: the map must follow every filter of the list."""
    if x >= 2**z or y >= 2**z:
        raise HTTPException(404, "Nie ma takiego kafla.")
    params = {**chosen.params, "z": z, "x": x, "y": y}
    template = _TILE_OUTLINES
    if z < SITE_OUTLINE_ZOOM:
        template = _TILE_POINTS
        params["max_points"] = MAX_TILE_POINTS
    # `replace`, not `format`: a filter's SQL may hold braces (the frozen gmina's JSON).
    sql = template.replace("{tone}", chosen.group_sql).replace("{where}", chosen.where_group)
    try:
        tile = session.execute(text(sql), params).scalar_one()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return Response(
        content=bytes(tile),
        media_type="application/vnd.mapbox-vector-tile",
        # Short, so an approved report or a new search shows up soon; long enough to pan back and forth.
        headers={"Cache-Control": "private, max-age=120"},
    )


def _mw_fact(row: Mapping[str, Any]) -> FactOut:
    """The estimate is area × density (config): source is the parcel area, confidence is estimated.

    `as_of` is the scoring run date, since the parcel data's own date is not stored yet.
    """
    return FactOut(
        value=row["estimated_mw"], source_id="egib", as_of=row["scored_at"], confidence="estimated"
    )


# Score items no data feeds yet (they always score 0), and categories that only add or subtract: neither is a
# "weak point" of the site. Same keys as `NOT_YET_KEYS` in web/src/lib/sites.ts.
_NOT_WEAKEST_KEYS = frozenset({"bonus_env", "bonus_seller"})
_NOT_WEAKEST_CATEGORIES = frozenset({"bonus", "penalty"})


@lru_cache(maxsize=4)
def _scoring_at(path: Path, mtime_ns: int) -> ScoringConfig:
    return load_scoring(path)


def _scoring() -> ScoringConfig:
    """The scoring config, read again only when the file changes: a list asks for it once per site."""
    path = get_settings().config_dir / "scoring.yaml"
    return _scoring_at(path, path.stat().st_mtime_ns)


def _items(detail: dict[str, Any]) -> list[dict[str, Any]]:
    station = (detail.get("features") or {}).get("published_gpz") or {}
    return with_current_wording(
        detail["score"]["items"],
        _scoring().grid.two_independent_110_lines_within_km,
        station.get("value"),
    )


def _published_gpz(features: dict[str, Any]) -> PublishedGpzOut | None:
    fact = features.get("published_gpz")
    if not fact:
        return None
    station = fact["value"]
    nearer = station["nearer"] or {}
    return PublishedGpzOut(
        **{k: station[k] for k in ("label", "km", "group", "match")},
        **{k: fact[k] for k in ("source_id", "as_of", "confidence")},
        nearer_label=nearer.get("label"),
        nearer_km=nearer.get("km"),
        text_pl=published_gpz_text(station) or "",
    )


def weakest_label(items: list[dict[str, Any]]) -> str | None:
    """The scored item furthest from its maximum, as a short Polish label; null when nothing falls short.

    Ties go to the item worth more points. A missing item says so, since "no data" is not the same as "bad".
    """
    candidates = [
        i
        for i in items
        if i["max_points"] > 0
        and i["key"] not in _NOT_WEAKEST_KEYS
        and i["category"] not in _NOT_WEAKEST_CATEGORIES
        and i["points"] < i["max_points"]
    ]
    if not candidates:
        return None
    worst = min(candidates, key=lambda i: (i["points"] / i["max_points"], -i["max_points"]))
    suffix = " (brak danych)" if worst["confidence"] == "missing" else ""
    return f"{worst['label_pl']}{suffix}"


def project_capacity_of(row: Mapping[str, Any]) -> tuple[float, float]:
    """project_mw and spare_ha as the scorer stored them; older rows get them from the area."""
    score = row["detail"]["score"]
    if score.get("project_mw") is not None and score.get("spare_ha") is not None:
        return score["project_mw"], score["spare_ha"]
    _, project_mw, spare_ha = project_capacity(row["area_ha"], _scoring().target)
    return project_mw, spare_ha


def it_power_of(project_mw: float) -> tuple[float, float]:
    """(IT MW, PUE): the project's connection power over the configured PUE. Display only, no score impact."""
    pue = _scoring().target.pue
    return project_mw / pue, pue


def _summary(row: Mapping[str, Any]) -> SiteSummary:
    # Parcel checks are not placed in a gmina: their rows carry no place columns.
    place_fields = ("gmina", "powiat", "voivodeship")
    derived = (
        "mw_fact",
        "profile_categories",
        "weakest_label_pl",
        "project_mw",
        "spare_ha",
        "it_mw",
        "pue",
        "it_fact",
    )
    fields = {
        k: row.get(k) if k in place_fields else row[k] for k in SiteSummary.model_fields if k not in derived
    }
    project_mw, spare_ha = project_capacity_of(row)
    it_mw, pue = it_power_of(project_mw)
    built, container = row.get("verdict_built"), row.get("verdict_container")
    categories = {"built": built, "container": container} if built and container else None
    if categories and row.get("verdict_pse100"):
        categories["pse100"] = row["verdict_pse100"]
    weakest = weakest_label(_items(row["detail"]))
    return SiteSummary(
        **fields,
        project_mw=project_mw,
        spare_ha=spare_ha,
        it_mw=it_mw,
        pue=pue,
        # Same provenance as the land capacity: parcel area through config, so estimated.
        it_fact=FactOut(value=it_mw, source_id="egib", as_of=row["scored_at"], confidence="estimated"),
        mw_fact=_mw_fact(row),
        profile_categories=categories,
        weakest_label_pl=weakest,
    )


def _fact_map(features: dict[str, Any]) -> dict[str, FactOut]:
    """Scalar facts only; list-valued ones (deposit_list) are read from the detail by the RTB annex."""
    return {
        k: FactOut(**v)
        for k, v in features.items()
        if v is not None and not isinstance(v.get("value"), list | dict)
    }


@router.get("/sites/{site_id}", response_model=SiteDetail)
def get_site(
    site_id: str,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
) -> SiteDetail:
    row = _site_row(session, site_id)
    if row is None:
        raise HTTPException(404, "Nie ma takiej lokalizacji.")
    try:
        detail = _site_detail(row)
    except (KeyError, TypeError, ValueError) as exc:
        # A row the scorer did not write as expected: log the details, never send them to the client.
        logger.exception("Malformed sites row %s", site_id)
        raise HTTPException(500, "Nie udało się wczytać danych tej lokalizacji.") from exc
    try:
        watched = session.execute(
            text("SELECT EXISTS (SELECT 1 FROM watches WHERE user_id = :u AND site_id = :s)"),
            {"u": user.id, "s": site_id},
        ).scalar_one()
        card = (
            session.execute(
                text("SELECT stage, owner_note FROM project_cards WHERE site_id = :s"), {"s": site_id}
            )
            .mappings()
            .first()
        )
        detail.power_evidence = load_power_evidence(session, site_id)
        detail.level2 = _with_job(detail.level2, session, site_id)
        detail.nearby_grid = NearbyGridOut(**session.execute(_NEARBY_GRID, {"s": site_id}).mappings().one())
        detail.feedback_open, detail.feedback_top_reason = open_summary(session, site_id)  # type: ignore[assignment]
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    detail.watched = watched
    if card is not None:
        detail.stage, detail.project_note = card["stage"], card["owner_note"]
    return detail


def _require_site(session: Session, site_id: str) -> None:
    try:
        found = session.execute(
            text("SELECT EXISTS (SELECT 1 FROM sites WHERE site_id = :s)"), {"s": site_id}
        ).scalar_one()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    if not found:
        raise HTTPException(404, "Nie ma takiej lokalizacji.")


@router.put("/sites/{site_id}/watch", response_model=WatchState)
def watch_site(
    site_id: str,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
) -> WatchState:
    """Idempotent: watching a watched site changes nothing. Per user."""
    _require_site(session, site_id)
    try:
        session.execute(
            text("INSERT INTO watches (user_id, site_id) VALUES (:u, :s) ON CONFLICT DO NOTHING"),
            {"u": user.id, "s": site_id},
        )
        session.commit()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return WatchState(watched=True)


@router.delete("/sites/{site_id}/watch", response_model=WatchState)
def unwatch_site(
    site_id: str,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
) -> WatchState:
    """Idempotent, and allowed for a site that has since left the list."""
    try:
        session.execute(
            text("DELETE FROM watches WHERE user_id = :u AND site_id = :s"), {"u": user.id, "s": site_id}
        )
        session.commit()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return WatchState(watched=False)


@router.put("/sites/{site_id}/project", response_model=ProjectState)
def put_project(
    site_id: str,
    body: ProjectBody,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
) -> ProjectState:
    """Puts the site in a stage (creating the project card) and optionally sets the note. Idempotent."""
    _require_site(session, site_id)
    note_given = "owner_note" in body.model_fields_set
    note = (body.owner_note or "").strip() or None
    try:
        row = (
            session.execute(
                text(
                    "INSERT INTO project_cards (site_id, stage, owner_note, updated_by) "
                    "VALUES (:s, :stage, :note, :u) "
                    "ON CONFLICT (site_id) DO UPDATE SET stage = EXCLUDED.stage, updated_at = now(), "
                    "updated_by = EXCLUDED.updated_by, "
                    "owner_note = CASE WHEN :note_given THEN EXCLUDED.owner_note "
                    "ELSE project_cards.owner_note END "
                    "RETURNING stage, owner_note, updated_at"
                ),
                {"s": site_id, "stage": body.stage, "note": note, "u": user.id, "note_given": note_given},
            )
            .mappings()
            .one()
        )
        session.commit()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return ProjectState(**row)


@router.delete("/sites/{site_id}/project", status_code=204)
def delete_project(site_id: str, session: Annotated[Session, Depends(db_session)]) -> Response:
    """Removes the project card for good, owner note included (brief 9.6). Idempotent."""
    try:
        session.execute(text("DELETE FROM project_cards WHERE site_id = :s"), {"s": site_id})
        session.commit()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return Response(status_code=204)


@router.get("/sites/{site_id}/prices", response_model=SitePrices)
def get_site_prices(site_id: str, session: Annotated[Session, Depends(db_session)]) -> SitePrices:
    """RCN land-price comparables around the site (10 km, 36 months; the powiat when too few) and the asking
    price with an outlier flag. Informational only: no score uses it."""
    try:
        prices = site_prices(session, site_id)
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    if prices is None:
        raise HTTPException(404, "Nie ma takiej lokalizacji.")
    return prices


@router.put("/sites/{site_id}/asking-price", response_model=SitePrices)
def put_asking_price(
    site_id: str,
    body: AskingPriceBody,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
) -> SitePrices:
    """Sets (or, with null, clears) the asking price in zł/m². One value for the whole team."""
    _require_site(session, site_id)
    try:
        if body.zl_m2 is None:
            session.execute(text("DELETE FROM site_asking_prices WHERE site_id = :s"), {"s": site_id})
        else:
            session.execute(
                text(
                    "INSERT INTO site_asking_prices (site_id, zl_m2, updated_by) VALUES (:s, :z, :u) "
                    "ON CONFLICT (site_id) DO UPDATE SET zl_m2 = EXCLUDED.zl_m2, updated_at = now(), "
                    "updated_by = EXCLUDED.updated_by"
                ),
                {"s": site_id, "z": body.zl_m2, "u": user.id},
            )
        session.commit()
        prices = site_prices(session, site_id)
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    if prices is None:
        raise HTTPException(404, "Nie ma takiej lokalizacji.")
    return prices


def load_power_evidence(session: Session, site_id: str) -> PowerEvidenceOut:
    """The stored evidence, or the default (`rumour`, not recorded) when the team has typed nothing."""
    row = (
        session.execute(
            text(
                "SELECT level, document_date, conditions_expiry, attachment_url, updated_at "
                "FROM power_evidence WHERE site_id = :s"
            ),
            {"s": site_id},
        )
        .mappings()
        .first()
    )
    return PowerEvidenceOut(**row, recorded=True) if row is not None else PowerEvidenceOut()


def load_node2_km(session: Session, site_id: str) -> float | None:
    """Distance in km to the second independent PSE station (`sites.node2_km`); None until it is filled."""
    value = session.execute(text("SELECT node2_km FROM sites WHERE site_id = :s"), {"s": site_id}).scalar()
    return None if value is None else float(value)


@router.put("/sites/{site_id}/power-evidence", response_model=PowerEvidenceOut)
def put_power_evidence(
    site_id: str,
    body: PowerEvidenceBody,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
) -> PowerEvidenceOut:
    """Records how firmly the power is documented (RTB export). Manual, team-wide, idempotent."""
    _require_site(session, site_id)
    try:
        session.execute(
            text(
                "INSERT INTO power_evidence (site_id, level, document_date, conditions_expiry, "
                "attachment_url, "
                "updated_by) VALUES (:s, :level, :doc, :expiry, :url, :u) "
                "ON CONFLICT (site_id) DO UPDATE SET level = EXCLUDED.level, "
                "document_date = EXCLUDED.document_date, conditions_expiry = EXCLUDED.conditions_expiry, "
                "attachment_url = EXCLUDED.attachment_url, updated_at = now(), "
                "updated_by = EXCLUDED.updated_by"
            ),
            {
                "s": site_id,
                "level": body.level,
                "doc": body.document_date,
                "expiry": body.conditions_expiry,
                "url": body.attachment_url,
                "u": user.id,
            },
        )
        session.commit()
        return load_power_evidence(session, site_id)
    except SQLAlchemyError as exc:
        raise _unavailable() from exc


@router.delete("/sites/{site_id}/power-evidence", status_code=204)
def delete_power_evidence(site_id: str, session: Annotated[Session, Depends(db_session)]) -> Response:
    """Back to the default (`rumour`). Idempotent, and allowed for a site that has since left the list."""
    try:
        session.execute(text("DELETE FROM power_evidence WHERE site_id = :s"), {"s": site_id})
        session.commit()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return Response(status_code=204)


@router.get("/sites/{site_id}/feedback", response_model=list[FeedbackOut])
def get_site_feedback(
    site_id: str,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
) -> list[FeedbackOut]:
    """Every report of this site, newest first; also for a site that has since left the list."""
    return list_for_site(session, site_id, user)


@router.post("/sites/{site_id}/feedback", response_model=FeedbackOut, status_code=201)
def post_site_feedback(
    site_id: str,
    body: FeedbackBody,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
) -> FeedbackOut:
    """A team member says the search got this site wrong. Stores the site as seen now; changes no score."""
    row = _site_row(session, site_id)
    if row is None:
        raise HTTPException(404, "Nie ma takiej lokalizacji.")
    return insert_feedback(session, site_id, body.reason, body.comment, build_snapshot(row), user)


def _site_row(session: Session, site_id: str) -> RowMapping | None:
    try:
        row = (
            session.execute(
                text(
                    f"SELECT p.*, {_PLACE_COLUMNS} FROM ("
                    f"SELECT {_SUMMARY_COLUMNS}, {_VERDICT_COLUMNS}, profiles, {_PLACE_SOURCE}, geom, "
                    "parcel_ids, "
                    "ST_AsGeoJSON(ST_Transform(geom, 4326)) AS geojson FROM sites WHERE site_id = :site_id"
                    f") p {_PLACE_JOINS}"
                ),
                {"site_id": site_id},
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return row


def _level2(detail: Mapping[str, Any]) -> Level2Out:
    depth, deepened_at = depth_of(dict(detail))
    return Level2Out(depth=2 if depth >= 2 else 1, deepened_at=deepened_at)


_NEARBY_GRID = text(
    """
    SELECT node_km AS pse_km, node2_km AS pse_second_km,
           (SELECT ST_Distance(b.geom, s.geom) / 1000.0 FROM substations b
            WHERE b.cls = 'GPZ_110_SN' AND b.station_class = 'operator_gpz'
            ORDER BY b.geom <-> s.geom LIMIT 1) AS operator_gpz_km,
           (SELECT ST_Distance(b.geom, s.geom) / 1000.0 FROM substations b
            WHERE b.cls = 'GPZ_110_SN' AND b.station_class = 'unknown'
            ORDER BY b.geom <-> s.geom LIMIT 1) AS unknown_station_km,
           (SELECT ST_Distance(b.geom, s.geom) / 1000.0 FROM substations b
            WHERE b.cls = 'GPZ_110_SN' AND b.station_class = 'customer'
            ORDER BY b.geom <-> s.geom LIMIT 1) AS customer_station_km,
           (SELECT ST_Distance(b.geom, s.geom) / 1000.0 FROM substations b
            WHERE b.cls = 'GPZ_110_SN' AND b.station_class = 'generator'
            ORDER BY b.geom <-> s.geom LIMIT 1) AS generator_station_km
    FROM sites s WHERE site_id = :s
    """
)

_DEEPEN_JOB = text(
    """
    SELECT id, status FROM jobs
    WHERE kind IN ('deepen', 'deepen_site') AND payload -> 'site_ids' @> to_jsonb(CAST(:s AS text))
    ORDER BY id DESC LIMIT 1
    """
)


def _with_job(level2: Level2Out, session: Session, site_id: str) -> Level2Out:
    job = session.execute(_DEEPEN_JOB, {"s": site_id}).first()
    if job is None:
        return level2
    return level2.model_copy(update={"job_id": job.id, "job_status": job.status})


@router.post("/sites/{site_id}/deepen", response_model=Level2Out)
def deepen_site(
    site_id: str,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
) -> Level2Out:
    """ "Sprawdź glebę i plan": queue level 2 (KIUG soil and KIMPZP point zoning) for this site.

    A few requests, so any signed-in user may ask, at most `funnel.on_demand_per_user_per_day` a UTC day.
    Idempotent while a job of this site is pending or running (it returns that job); refused for a site that
    was checked within `funnel.max_age_days`.
    """
    row = _site_row(session, site_id)
    if row is None:
        raise HTTPException(404, "Nie ma takiej lokalizacji.")
    level2 = _level2(row["detail"])
    try:
        # One request at a time, so a double click cannot queue two jobs.
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext('dclh_deepen'))"))
        level2 = _with_job(level2, session, site_id)
        if level2.job_status in ("pending", "running"):
            return level2
        if site_id in fresh_site_ids(session, [site_id]):
            raise HTTPException(409, "Gleba i plan tej lokalizacji były sprawdzone niedawno.")
        cap = load_scoring().funnel.on_demand_per_user_per_day
        day_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        used = session.execute(
            text(
                "SELECT count(*) FROM jobs WHERE kind IN ('deepen', 'deepen_site') "
                "AND requested_by = :u AND created_at >= :d"
            ),
            {"u": user.email, "d": day_start},
        ).scalar_one()
        if used >= cap:
            raise HTTPException(
                429,
                f"Dzienny limit sprawdzeń gleby i planu ({cap} na osobę) został wykorzystany. Spróbuj jutro.",
            )
        job = enqueue(session, DEEPEN_SITE, {"site_ids": [site_id]}, requested_by=user.email)
        session.commit()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return level2.model_copy(update={"job_id": job.id, "job_status": "pending"})


def _site_detail(row: RowMapping) -> SiteDetail:
    detail = row["detail"]
    score = detail["score"]
    return SiteDetail(
        **_summary(dict(row)).model_dump(),
        parcel_ids=row["parcel_ids"],
        scored_at=row["scored_at"],
        exclusions=score["exclusions"],
        categories=score["categories"],
        items=_items(detail),
        features=_fact_map(detail["features"]),
        geometry=json.loads(row["geojson"]),
        map=SiteMapOut(**build_sheet(wkb.loads(row["geom"], hex=True), [], margin_m=MAP_MARGIN_M)),
        profiles=row.get("profiles"),
        level2=_level2(detail),
        published_gpz=_published_gpz(detail["features"]),
    )


@router.get(
    "/sites/{site_id}/orthophoto",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
def get_site_orthophoto(site_id: str, session: Annotated[Session, Depends(db_session)]) -> Response:
    """The Geoportal orthophoto for exactly the card map's box, asked for only when the card shows it."""
    try:
        geom = session.execute(
            text("SELECT geom FROM sites WHERE site_id = :site_id"), {"site_id": site_id}
        ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    if geom is None:
        raise HTTPException(404, "Nie ma takiej lokalizacji.")
    sheet = build_sheet(wkb.loads(geom, hex=True), [], margin_m=MAP_MARGIN_M)
    try:
        wanted = request_for_sheet(tuple(sheet["origin_2180"]), tuple(sheet["bbox_m"]))
    except ValueError as exc:
        raise HTTPException(404, "Ta lokalizacja jest za duża na ortofotomapę.") from exc
    settings = get_settings()
    _, cache = build_client(settings)
    try:
        picture = fetch_orthophoto(wanted, user_agent=settings.user_agent, cache=cache)
    except OrthophotoUnavailable as exc:
        raise HTTPException(
            502, "Geoportal nie zwrócił ortofotomapy dla tego miejsca. Spróbuj za chwilę."
        ) from exc
    return Response(picture, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
