"""Build the Phase 3 layers from parsed DSO capacity and PSE point tables (plan Phase 3).

Inputs are the tables that the manual connectors in `sources/manual.py` return. Nothing here reads files
or the network, so the same code runs on the VPS and in tests.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

from dclh_pipeline.model.features import GeomIndex, GpzCapacityItem, GpzCapacityLayer, PointLayer
from dclh_pipeline.model.gpz_match import (
    GpzCandidate,
    MatchResult,
    match_gpz_names,
    normalise_name,
)
from dclh_pipeline.model.provenance import Confidence

log = logging.getLogger(__name__)

# A DSO's own coordinates and OSM's point for the same station lie within about 140 m of each other
# (Tauron's 513 rows against OSM, 29.12.2026); the next station is 400 m away or more.
SAME_PLACE_M = 150.0
# A station of the same name this close to a published one is that station, drawn elsewhere on the map.
SAME_NAME_M = 1000.0


def build_gpz_capacity_layer(
    capacity: pd.DataFrame,
    candidates: Sequence[GpzCandidate],
    *,
    manual: Mapping[str, Mapping[str, int]] | None = None,
    stations: Sequence[GpzCandidate] = (),
    min_score: float = 90.0,
) -> tuple[GpzCapacityLayer, list[MatchResult]]:
    """Match each DSO GPZ row to a substation and keep the matched ones.

    `capacity` has the columns `dso`, `gpz_name`, `published_mw` (NaN when nothing is published) and `as_of`.
    Rows that also carry `x_2180`/`y_2180` (the DSO publishes the location, as Tauron does) are placed there
    without name matching, at verified confidence; `osm_id` is then the station found at that place.
    Rows that give one station different values are ambiguous: none of them is used.
    `manual` is keyed by DSO id, then by the normalised DSO GPZ name (see `load_gpz_mapping`). `stations` are
    all substations (`station_points`): a manual mapping may point at any of them, named or not.
    Returns the layer and one `MatchResult` per input row, so the owner can see every miss and its reason.
    """
    manual = manual or {}
    by_key = {c.key: c for c in stations} | {c.key: c for c in candidates}
    items: list[GpzCapacityItem] = []
    results: list[MatchResult] = []
    if {"x_2180", "y_2180"} <= set(capacity.columns):
        located = capacity["x_2180"].notna() & capacity["y_2180"].notna()
        for rec in capacity[located].to_dict("records"):
            point, listed_by, gpz_name = (
                Point(float(rec["x_2180"]), float(rec["y_2180"])),
                str(rec["dso"]),
                str(rec["gpz_name"]),
            )
            osm_id, match = _station_at(
                point, gpz_name, candidates, manual.get(listed_by, {}).get(normalise_name(gpz_name))
            )
            items.append(
                GpzCapacityItem(
                    geom=point,
                    osm_id=osm_id,
                    match=match,
                    group=_text(rec.get("group_name")),
                    source_id=listed_by,
                    gpz_name=gpz_name,
                    mw=None if pd.isna(rec["published_mw"]) else float(rec["published_mw"]),
                    as_of=_as_datetime(rec["as_of"]),
                    confidence=Confidence.VERIFIED,
                )
            )
            results.append(
                MatchResult(
                    str(rec["dso"]),
                    str(rec["gpz_name"]),
                    None,
                    100.0,
                    "published",
                    "lokalizacja podana przez OSD",
                )
            )
        capacity = capacity[~located]
    for dso, rows in capacity.groupby("dso", sort=True):
        matched = match_gpz_names(
            str(dso),
            list(rows["gpz_name"]),
            candidates,
            manual=manual.get(str(dso)),
            manual_targets=by_key.keys(),
            min_score=min_score,
        )
        results.extend(matched)
        names, mws, dates = list(rows["gpz_name"]), list(rows["published_mw"]), list(rows["as_of"])
        groups = list(rows["group_name"]) if "group_name" in rows else [None] * len(rows)
        for name, published, as_of, group_name, result in zip(
            names, mws, dates, groups, matched, strict=True
        ):
            if result.candidate_key is None:
                continue
            items.append(
                GpzCapacityItem(
                    geom=by_key[result.candidate_key].geom,
                    osm_id=result.candidate_key,
                    match="manual" if result.method == "manual" else "name",
                    group=_text(group_name),
                    source_id=str(dso),
                    gpz_name=str(name),
                    mw=None if pd.isna(published) else float(published),
                    as_of=_as_datetime(as_of),
                    confidence=Confidence.VERIFIED if result.method == "manual" else Confidence.ESTIMATED,
                )
            )
    items = _without_conflicts(items)
    return GpzCapacityLayer.build(items, _covered(items, [*candidates, *stations])), results


def _station_at(
    point: Point, name: str, candidates: Sequence[GpzCandidate], manual: int | None
) -> tuple[int | None, str]:
    """The OSM station at a place the DSO gave, and how it was found. Identity only: the MW stays at `point`.

    The names often differ ("Kiedrzyn" is OSM's "Kiedzyn", "PDA" is "Podleśna"), so one station at the place
    is enough. With several, the one of the same name is taken, else none.
    """
    if manual is not None:
        return manual, "manual"
    here = [c for c in candidates if c.geom.distance(point) <= SAME_PLACE_M]
    same_name = [c for c in here if normalise_name(c.name) == normalise_name(name)]
    if same_name:
        return min(same_name, key=lambda c: (c.geom.distance(point), c.key)).key, "location_and_name"
    return (here[0].key if len(here) == 1 else None), "location"


def _same_station(a: GpzCapacityItem, b: GpzCapacityItem) -> bool:
    if a.osm_id is not None and b.osm_id is not None:
        return a.osm_id == b.osm_id
    same_name = normalise_name(a.gpz_name) == normalise_name(b.gpz_name)
    return same_name and a.geom.distance(b.geom) <= SAME_PLACE_M


def _without_conflicts(items: list[GpzCapacityItem]) -> list[GpzCapacityItem]:
    """Blank the value of a station that is published twice with different MW: we cannot tell which holds.

    Two busbar sections with one value ("Łabędy sekcja 1" and "sekcja 2") are not a conflict. Rows tied to one
    OSM station are compared however far apart their points lie; only a row without one goes by the distance.
    """
    of_station: dict[int, set[float]] = defaultdict(set)
    for i in items:
        if i.osm_id is not None and i.mw is not None:
            of_station[i.osm_id].add(i.mw)
    index = GeomIndex(i.geom for i in items)
    out = []
    for item in items:
        twins = [items[k] for k in index.indices_within_m(item.geom, SAME_PLACE_M)]
        values = {t.mw for t in twins if t.mw is not None and _same_station(item, t)}
        values |= of_station[item.osm_id] if item.osm_id is not None else set()
        if item.mw is not None and len(values) > 1:
            log.warning("%s %s: conflicting values %s, not used", item.source_id, item.gpz_name, values)
            item = replace(item, mw=None)
        out.append(item)
    return out


def _covered(items: Sequence[GpzCapacityItem], stations: Iterable[GpzCandidate]) -> set[int]:
    """OSM ids of the stations the published values speak for: at the same place, or a second OSM object of
    the same name within `SAME_NAME_M`. Such a station is never "nearer, without data"."""
    published = [i for i in items if i.mw is not None]
    index = GeomIndex(i.geom for i in published)
    names = [normalise_name(i.gpz_name) for i in published]
    covered = {i.osm_id for i in published if i.osm_id is not None}
    for station in stations:
        near = index.indices_within_m(station.geom, SAME_NAME_M)
        name = normalise_name(station.name) if near else ""
        if any(
            published[k].geom.distance(station.geom) <= SAME_PLACE_M or (name and names[k] == name)
            for k in near
        ):
            covered.add(station.key)
    return covered


def _text(value: Any) -> str | None:
    return None if value is None or pd.isna(value) or not str(value).strip() else str(value).strip()


def locate_points(
    points: gpd.GeoDataFrame,
    source_id: str,
    candidates: Sequence[GpzCandidate],
    *,
    min_score: float = 90.0,
) -> tuple[gpd.GeoDataFrame, list[MatchResult]]:
    """Give the rows without a geometry the location of the station they name (a PSE list has no coordinates).

    `candidates` are the stations to look in (for PSE lists, the named 220/400 kV nodes). Rows that already
    have a geometry are kept as they are. Rows whose name matches no station clearly are dropped and come
    back as unmatched results, so the report shows them. Each distinct name is matched once.
    """
    missing = points.geometry.isna() | points.geometry.is_empty
    names = sorted(set(points.loc[missing, "name"]))
    results = match_gpz_names(source_id, names, candidates, min_score=min_score)
    by_key = {c.key: c.geom for c in candidates}
    where = {r.dso_gpz_name: by_key[r.candidate_key] for r in results if r.candidate_key is not None}
    located = points.copy()
    located.loc[missing, "geometry"] = [where.get(n) for n in points.loc[missing, "name"]]
    keep = located.geometry.notna()
    return gpd.GeoDataFrame(located[keep], geometry="geometry", crs=points.crs), results


def build_point_layer(points: gpd.GeoDataFrame, source_id: str) -> PointLayer:
    """Index one PSE point list. An empty list still gives a layer, so "nothing listed" is a real answer."""
    as_of = _as_datetime(points["as_of"].max()) if len(points) else None
    return PointLayer(
        source_id=source_id,
        as_of=as_of,
        confidence=Confidence.ESTIMATED,  # coordinates from a list are approximate
        index=GeomIndex(points.geometry),
    )


def _as_datetime(value: Any) -> datetime | None:
    if value is None or pd.isna(value):
        return None
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    return stamp.to_pydatetime()
