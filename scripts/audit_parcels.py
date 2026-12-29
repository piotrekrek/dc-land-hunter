"""Offline sensitivity audit on the same EPSG:2180 seed parcels as a search."""

import argparse
import json
from pathlib import Path

import geopandas as gpd
from shapely import union_all

from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.sites import Parcel, cluster_sites
from dclh_pipeline.scoring.zones import area_zone, lowest_ha_min, zoned_config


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
    minimum = lowest_ha_min(cfg, union_all(list(shapes)).envelope)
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
    covered = {pid for site in original for pid in site.parcel_ids}
    changes = []
    for site in expanded:
        added = sorted(set(site.parcel_ids) - covered)
        if added:
            changes.append(
                dict(
                    site_id=site.site_id,
                    area_ha=site.area_ha,
                    added=added,
                    kind="new" if len(added) == len(site.parcel_ids) else "extension",
                )
            )
    return dict(original=len(original), expanded=len(expanded), changes=changes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    print(json.dumps(audit(gpd.read_file(parser.parse_args().seed, rows=10001), load_scoring()), indent=2))
