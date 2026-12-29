"""Offline geometry audit for a pair of neighbouring powiats. No scores are exported.

Call audit(parcels, areas, grid, cfg) on two EPSG:2180 area polygons, one bounded extract
of whole parcels INCLUDING rows outside today's seed, and the same frozen GridIndex.
Use a small window spanning the border, then repeat with a wider window to test stability.
Areas may be clipped to the window. Keep source and snapshot dates alongside local results.
The supplied parcels stand in for every tile response. This tests selection, not WFS coverage.
"""

from dclh_pipeline.model.features import SiteLayers, passes_grid_prefilter
from dclh_pipeline.search import grid_seed_area, run_search


def audit(parcels, areas, grid, cfg):
    """Count distinct standard memberships before hard exclusions and exact grid misses."""
    for frame in (areas, parcels):
        g = frame.geometry
        if frame.crs is None or frame.crs.to_epsg() != 2180:
            raise ValueError("use EPSG:2180")
        if not (g.is_valid & ~g.is_empty & g.geom_type.isin(["Polygon", "MultiPolygon"])).all():
            raise ValueError("expected valid polygons")
    if len(areas) != 2 or not 1 <= len(parcels) <= 10000:
        raise ValueError("expected two areas and 1-10000 parcels")
    a, b = areas.geometry
    if not a.touches(b) or a.intersection(b).length == 0:
        raise ValueError("expected a shared edge and no overlap")
    ids = parcels["parcel_id"]
    if not ids.is_unique or not all(isinstance(s, str) and s.strip() for s in ids):
        raise ValueError("expected unique text parcel IDs")
    combined = a.union(b)
    points = parcels.geometry.representative_point()
    left = set(ids[points.within(a)])
    right = set(ids[points.within(b)])
    interior = points.within(combined)
    seam = set(ids[interior]) - left - right
    seed = grid_seed_area(combined, grid, cfg.prefilter)
    outside = parcels.geometry[interior & ~parcels.geometry.intersects(seed)]
    exact_misses = sum(passes_grid_prefilter(g.intersection(combined), grid, cfg.prefilter) for g in outside)

    def memberships(area):
        result = run_search(area, SiteLayers(grid=grid), cfg, lambda tiles: parcels)
        return {frozenset(s.site.parcel_ids) for s in result.scored if s.kind == "standard"}

    separate = memberships(a) | memberships(b)
    joint = memberships(combined)
    prior = set().union(*separate)
    gained = joint - separate
    cross = [s for s in gained if s & left and s & right]
    return dict(
        separate=len(separate),
        joint=len(joint),
        lost_memberships=len(separate - joint),
        added_memberships=len(gained),
        cross_border=len(cross),
        cross_without_prior_standard_overlap=sum(s.isdisjoint(prior) for s in cross),
        seam_points=len(seam),
        outside_seed=len(outside),
        exact_grid_misses=exact_misses,
    )
