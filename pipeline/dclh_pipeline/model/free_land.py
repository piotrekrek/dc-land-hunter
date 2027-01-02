"""Rate the unbuilt part of a built-up site on its own (owner's decision 2.01.2027).

A cluster with more than `built_up_pct_over` under buildings is "Odpada" as a whole, also when a few halls at
one end leave enough empty parcels beside them. Here such a cluster is cut along parcel borders: the parcels
that are not built up, in connected pieces of the minimum area, become sites of their own. The rest stays a
cluster too, held to the minimum area like any other, so no parcel is in two sites.

Limits: a parcel is never divided, so one large parcel with a hall on it stays whole. BDOT10k has no yards or
car parks, so a free parcel can still belong to the plant next to it: the verdict asks for a look at the photo
(`cut_from_built_up`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from shapely.geometry.base import BaseGeometry

from dclh_pipeline.model.features import GridIndex, Layer, overlap_pct, powered_brownfield
from dclh_pipeline.model.sites import FREE_LAND_FLAG, Parcel, Site, cluster_sites

CUT_FLAG = "free_part_cut_off"  # what is left of that cluster


def built_up_share(geom: BaseGeometry, buildings: Layer) -> float:
    """Percent of `geom` under buildings."""
    return overlap_pct(geom, buildings.index.within_m(geom, 0.0))


def split_free_land(
    site: Site,
    parcels: Mapping[str, Parcel],
    buildings: Layer,
    *,
    built_up_pct_over: float,
    minimum_ha: Callable[[BaseGeometry], float],
    industrial: Layer | None,
    grid: GridIndex,
    mw_per_ha: float,
    split_suggestion_ha: float,
) -> list[Site]:
    """`[site]` when nothing is gained, else its free parts followed by the built-up rest.

    A powered brownfield stays whole: its halls may come down with it, and it is not rejected for them.
    """
    if built_up_share(site.geom, buildings) <= built_up_pct_over:
        return [site]
    brownfield = powered_brownfield(site.geom, industrial, grid)
    if brownfield is not None and brownfield.value:
        return [site]

    def pieces(of: Sequence[Parcel], flag: str) -> list[Site]:
        sites = cluster_sites(of, mw_per_ha=mw_per_ha, split_suggestion_ha=split_suggestion_ha)
        return [replace(s, flags=[*s.flags, flag]) for s in sites]

    own = [parcels[pid] for pid in site.parcel_ids]
    empty = [p for p in own if built_up_share(p.geom, buildings) <= built_up_pct_over]
    free = [s for s in pieces(empty, FREE_LAND_FLAG) if s.area_ha >= minimum_ha(s.geom)]
    if not free:
        return [site]
    used = {pid for s in free for pid in s.parcel_ids}
    return free + pieces([p for p in own if p.parcel_id not in used], CUT_FLAG)
