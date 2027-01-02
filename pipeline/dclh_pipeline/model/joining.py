"""Join parcel clusters across a powiat border (owner's decision 30.12.2026).

Each powiat is searched and clustered on its own. Land that goes on across the border is then two pieces, and
a piece below the minimum area was dropped. Here the pieces of the searched powiat are joined with the stored
pieces of its neighbours, by the rule a cluster inside a powiat follows: at most `GAP_M` apart, and together
no larger than the size at which a cluster is cut.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from shapely import STRtree, union_all
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.model.sites import FREE_LAND_FLAG, GAP_M, Site, parcels_site

JOINED_FLAG = "joined_powiats"


@dataclass(frozen=True)
class Piece:
    """One parcel cluster that reaches the border of its powiat."""

    powiat: str
    parcel_ids: tuple[str, ...]
    geom: BaseGeometry
    free_part: bool = False  # cut from a built-up cluster (`free_land.py`)


@dataclass(frozen=True)
class Joined:
    site: Site
    powiats: tuple[str, ...]  # the powiat holding most of the land first


def border_pieces(sites: Sequence[Site], area: BaseGeometry, powiat: str) -> list[Piece]:
    """The clusters that reach the border of `area`, whatever their size."""
    border = area.boundary
    return [
        Piece(powiat, s.parcel_ids, s.geom, FREE_LAND_FLAG in s.flags)
        for s in sites
        if s.geom.distance(border) <= GAP_M
    ]


def join_pieces(
    own: Sequence[Piece], others: Sequence[Piece], *, max_ha: float, mw_per_ha: float, gap_m: float = GAP_M
) -> list[Joined]:
    """The joined sites that hold at least one piece of `own` and one of `others`.

    The pair with the smallest area together is joined first (ties by parcel id), so the order of the input
    never matters. Only pieces of different powiats are joined to each other: two pieces of one powiat were
    kept apart by its own search, and meet only through a piece on the other side.
    """
    pieces = [*own, *others]
    tree = STRtree([p.geom for p in pieces])
    pairs = {
        (int(i), int(j))
        for i in range(len(own))
        for j in tree.query(pieces[i].geom, predicate="dwithin", distance=gap_m)
        if pieces[i].powiat != pieces[int(j)].powiat
    }
    group = {i: frozenset([i]) for i in range(len(pieces))}

    areas = [float(p.geom.area) / 10_000 for p in pieces]

    def ha(members: frozenset[int]) -> float:
        return sum(areas[i] for i in sorted(members))

    def ids(members: frozenset[int]) -> list[str]:
        return sorted(pid for i in members for pid in pieces[i].parcel_ids)

    while True:
        unions = {group[i] | group[j] for i, j in pairs if group[i] != group[j]}
        smallest = min((ha(u) for u in unions), default=None)
        if smallest is None or smallest > max_ha:
            break
        chosen = min((u for u in unions if ha(u) == smallest), key=ids)
        for i in chosen:
            group[i] = chosen

    out = []
    for members in {g for g in group.values() if len(g) > 1}:
        land: dict[str, float] = {}
        for i in members:
            land[pieces[i].powiat] = land.get(pieces[i].powiat, 0.0) + areas[i]
        powiats = tuple(sorted(land, key=lambda t: (-land[t], t)))
        flags = ["multi_parcel", "no_zone", JOINED_FLAG]
        if any(pieces[i].free_part for i in members):
            flags.append(FREE_LAND_FLAG)
        site = parcels_site(
            ids(members),
            union_all([pieces[i].geom for i in members]),
            mw_per_ha=mw_per_ha,
            flags=flags,
        )
        out.append(Joined(site, powiats))
    return sorted(out, key=lambda j: j.site.site_id)
