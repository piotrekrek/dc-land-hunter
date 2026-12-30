"""Gross parcel sensitivity in EPSG:2180. No inference about permits, ownership or capacity."""

from dataclasses import dataclass
from datetime import datetime
from itertools import combinations
from typing import Literal

import numpy as np
import shapely as sh
from shapely.geometry.base import BaseGeometry
from shapely.ops import polylabel

from dclh_pipeline.config import ScoringConfig
from dclh_pipeline.parcel_input import MAX_INPUTS
from dclh_pipeline.scoring.zones import area_zone, zoned_config

WIDTH, DEPTH = 200, 120


@dataclass(frozen=True)
class ParcelLoss:
    parcel_id: str
    remaining_ha: float
    effect: Literal["below_minimum", "no_fit_found", "retained"]


@dataclass(frozen=True)
class PurchaseSet:
    """Estimated from the parent preview's ULDK outlines at its as_of date."""

    method: Literal["exhaustive", "greedy"]
    parcel_ids: list[str]
    area_ha: float
    contiguous_ha: float
    omitted_ha: float


@dataclass(frozen=True)
class LayoutPreview:
    source_id: str
    as_of: datetime
    confidence: Literal["estimated"]
    minimum_ha: float
    largest_ha: float
    width_m: int
    depth_m: int
    # Screen coordinates in metres (east, negative north), including holes.
    outlines: dict[str, list[list[list[float]]]]
    footprint: list[list[float]] | None
    losses: list[ParcelLoss]
    purchase: PurchaseSet | None = None


def _templates() -> np.ndarray:
    corners = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * [WIDTH / 2, DEPTH / 2]
    angles = np.radians(np.arange(0, 180, 5))
    c, s = np.cos(angles), np.sin(angles)
    return np.asarray(corners @ np.array([[c, s], [-s, c]]).transpose(2, 0, 1))


_TEMPLATES = _templates()


def _screen(ring: BaseGeometry) -> list[list[float]]:
    return [[float(x), -float(y)] for x, y in sh.get_coordinates(ring)]


def _fit(parts: list[BaseGeometry], minimum: float) -> list[list[float]] | None:
    # Bounded search. Every returned rectangle is covered by one qualifying polygon.
    for part in parts:
        if part.area < minimum * 10000:
            continue
        x, y, X, Y = part.bounds
        if min(X - x, Y - y) < DEPTH:
            continue
        # A pole of inaccessibility is a better first centre than the centroid on irregular sites.
        pole = polylabel(part, tolerance=1.0)
        if pole.distance(part.boundary) + 1.1 < DEPTH / 2:
            continue
        gx, gy = np.meshgrid(
            np.linspace(x + DEPTH / 2, X - DEPTH / 2, 15), np.linspace(y + DEPTH / 2, Y - DEPTH / 2, 15)
        )
        # Refine around the pole when the global grid is coarse on long or bent plots.
        local_x, local_y = np.meshgrid(pole.x + np.arange(-20, 21, 5), pole.y + np.arange(-20, 21, 5))
        # Narrow wings can have their own usable centres far from the pole.
        cores = sh.get_parts(part.buffer(-DEPTH / 2))
        centers = np.vstack(
            [
                sh.get_coordinates(pole),
                sh.get_coordinates(sh.point_on_surface(cores[:32])),
                sh.get_coordinates(sh.centroid(cores[:32])),
                sh.get_coordinates(part.centroid),
                sh.get_coordinates(part.representative_point()),
                np.column_stack([local_x.ravel(), local_y.ravel()]),
                np.column_stack([gx.ravel(), gy.ravel()]),
            ]
        )
        sh.prepare(part)
        centers = centers[sh.contains_xy(part, centers[:, 0], centers[:, 1])]
        for offset in range(0, len(centers), 8):
            coords = centers[offset : offset + 8, None, None, :] + _TEMPLATES
            candidates = sh.polygons(coords.reshape(-1, 4, 2))
            matches = np.flatnonzero(sh.covers(part, candidates))
            if matches.size:
                return _screen(candidates[matches[0]].exterior)
    return None


def _purchase(
    parcels: dict[str, BaseGeometry], whole: BaseGeometry, rectangle: BaseGeometry, minimum: float
) -> PurchaseSet | None:
    """Minimise lot count for the displayed footprint, with gross area then IDs breaking ties.

    Test each selection as a union: two individually optional parcels may not both be optional.
    Use the original threshold and require a single qualifying component covering the entire rectangle.
    """
    ids = tuple(sorted(parcels))
    method: Literal["exhaustive", "greedy"] = "exhaustive" if len(ids) <= 7 else "greedy"

    areas = {k: parcels[k].area for k in ids}

    def check(keys: tuple[str, ...]) -> PurchaseSet | None:
        # Fast upper bound with a tiny tolerance before the exact union test.
        if keys != ids and sum(areas[k] for k in keys) + 0.01 < minimum * 10000:
            return None
        geom = whole if keys == ids else sh.union_all([parcels[k] for k in keys])
        for part in sh.get_parts(geom):
            if part.area >= minimum * 10000 and part.covers(rectangle):
                return PurchaseSet(
                    method,
                    list(keys),
                    geom.area / 10000,
                    part.area / 10000,
                    max(0.0, whole.area - geom.area) / 10000,
                )
        return None

    if method == "exhaustive":
        # At most 127 subsets. A rectangle search is never repeated here.
        for size in range(1, len(ids) + 1):
            choices = (check(keys) for keys in combinations(ids, size))
            best = min(
                (c for c in choices if c is not None), key=lambda c: (c.area_ha, c.parcel_ids), default=None
            )
            if best is not None:
                return best
        return None

    # Above the cap, discard larger parcels first. Once an omission fails, further
    # removals cannot restore coverage or area, so one pass suffices for this order.
    selected = ids
    best = check(ids)
    for key in sorted(ids, key=lambda k: (areas[k], k), reverse=True):
        if len(selected) == 1:
            break
        trial = tuple(k for k in selected if k != key)
        candidate = check(trial)
        if candidate is not None:
            selected, best = trial, candidate
    return best


def preview(parcels: dict[str, BaseGeometry], cfg: ScoringConfig, checked: datetime) -> LayoutPreview | None:
    if (
        not 1 <= len(parcels) <= MAX_INPUTS
        or sum(sh.get_num_coordinates(g) for g in parcels.values()) > 10000
    ):
        return None
    if any(
        g.geom_type not in ("Polygon", "MultiPolygon") or g.is_empty or not g.is_valid
        for g in parcels.values()
    ):
        return None
    whole = sh.union_all(list(parcels.values()))
    if sum(g.area for g in parcels.values()) - whole.area > 0.01:
        return None
    # Hold the original target fixed when the centroid moves after removal.
    minimum = zoned_config(cfg, area_zone(cfg, whole)).target.ha_min
    parts = sorted(sh.get_parts(whole), key=lambda p: p.area, reverse=True)
    largest = parts[0].area / 10000
    footprint = _fit(parts, minimum)
    original = sh.Polygon([(x, -y) for x, y in footprint]) if footprint else None
    losses: list[ParcelLoss] = []
    if largest >= minimum and len(parcels) > 1:
        for key in parcels:
            remaining = sh.union_all([g for k, g in parcels.items() if k != key])
            rest = list(sh.get_parts(remaining))
            area = max(p.area for p in rest) / 10000
            if area < minimum:
                losses.append(ParcelLoss(key, area, "below_minimum"))
            elif (
                original is not None
                and not any(p.area >= minimum * 10000 and p.covers(original) for p in rest)
                and _fit(rest, minimum) is None
            ):
                losses.append(ParcelLoss(key, area, "no_fit_found"))
            else:
                losses.append(ParcelLoss(key, area, "retained"))
    outlines = {k: [_screen(r) for p in sh.get_parts(g) for r in sh.get_rings(p)] for k, g in parcels.items()}
    return LayoutPreview(
        "uldk",
        checked,
        "estimated",
        minimum,
        largest,
        WIDTH,
        DEPTH,
        outlines,
        footprint,
        losses,
        _purchase(parcels, whole, original, minimum) if original is not None else None,
    )
