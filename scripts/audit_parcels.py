"""Offline sensitivity audit on the same EPSG:2180 seed parcels as a search.

`changes` lists every site that differs without the minimum parcel size; `originals` says what became of each
current site that differs. `road_like` marks a shape under the compactness floor of the scoring: often a road.
Whether land crosses a road or can be assembled still needs a look at the map.
"""

import argparse
import json
from pathlib import Path

import geopandas as gpd
from shapely import union_all

from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.sites import Parcel, cluster_sites
from dclh_pipeline.scoring.zones import area_zone, split_minimum, zoned_config


def audit(frame, cfg):
    if frame.crs is None or frame.crs.to_epsg() != 2180 or not 0 < len(frame) <= 10000:
        raise ValueError("Provide 1–10000 seed parcels in EPSG:2180")
    ids = frame["parcel_id"]
    shapes = frame.geometry
    if (
        ids.isna().any()
        or ids.astype(str).duplicated().any()
        or not shapes.is_valid.all()
        or (shapes.area <= 0).any()
    ):
        raise ValueError("Expected unique parcel IDs and valid polygon geometries")
    parcels = [Parcel(str(i), None, g) for i, g in zip(ids, shapes, strict=True)]
    minimum = split_minimum(cfg, union_all(list(shapes)).envelope)
    target = cfg.target

    def eligible(group):
        sites = cluster_sites(
            group,
            mw_per_ha=target.mw_per_ha,
            split_suggestion_ha=target.large_site_split_ha,
            max_site_ha=target.large_site_split_ha,
            min_piece_ha=minimum,
        )
        return [s for s in sites if s.area_ha >= zoned_config(cfg, area_zone(cfg, s.geom)).target.ha_min]

    original = eligible([p for p in parcels if p.geom.area / 10000 >= cfg.search.min_parcel_ha])
    expanded = eligible(parcels)
    ha = {p.parcel_id: p.geom.area / 10000 for p in parcels}
    before = {pid: site.site_id for site in original for pid in site.parcel_ids}
    after = {pid: site.site_id for site in expanded for pid in site.parcel_ids}
    same = {site.site_id for site in original} & {site.site_id for site in expanded}

    def fate(site):
        into = sorted({after[pid] for pid in site.parcel_ids if pid in after})
        lost = sum(ha[pid] for pid in site.parcel_ids if pid not in after)
        return dict(site_id=site.site_id, area_ha=site.area_ha, into=into, lost_ha=lost)

    originals = [fate(site) for site in original if site.site_id not in same]
    split = {o["site_id"] for o in originals if len(o["into"]) > 1 or o["lost_ha"] > 0}

    def change(site):
        sources = sorted({before[pid] for pid in site.parcel_ids if pid in before})
        if not sources:
            kind = "new"
        elif split & set(sources):
            kind = "split"  # holds part of a current site that was cut differently, maybe with more land
        else:
            kind = "merge" if len(sources) > 1 else "extension"
        return dict(
            site_id=site.site_id,
            area_ha=site.area_ha,
            added=sorted(pid for pid in site.parcel_ids if pid not in before),
            kind=kind,
            sources=sources,
            parcels=len(site.parcel_ids),
            small_parcels=sum(ha[pid] < cfg.search.min_parcel_ha for pid in site.parcel_ids),
            compactness=round(site.compactness, 3),
            road_like=site.compactness < cfg.land.compactness_min,
            largest_part_ha=max(g.area for g in getattr(site.geom, "geoms", [site.geom])) / 10000,
        )

    return dict(
        original=len(original),
        expanded=len(expanded),
        changes=[change(site) for site in expanded if site.site_id not in same],
        originals=originals,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    print(json.dumps(audit(gpd.read_file(parser.parse_args().seed, rows=10001), load_scoring()), indent=2))
