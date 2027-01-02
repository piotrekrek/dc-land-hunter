"""Area zones: a lower minimum area near a city (`area_zones` in `config/scoring.yaml`).

A standard site whose centroid lies within a zone is scored with the zone's minimum instead of `target.ha_min`
(hard filter, net area, housing clearance, land size points) and, if set, the zone's density. The built
profile's minimum drops to the same value. Small plots keep their own size range.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.config import AreaZone, ProfilesConfig, ProfileSpec, ScoringConfig, Target


def area_zone(cfg: ScoringConfig, geom: BaseGeometry | None) -> AreaZone | None:
    """The zone holding the centroid of `geom` (EPSG:2180); with several, the one with the lowest minimum."""
    if geom is None or geom.is_empty or not cfg.area_zones:
        return None
    c = geom.centroid
    inside = [
        z
        for z in cfg.area_zones
        if math.hypot(c.x - z.centre_2180[0], c.y - z.centre_2180[1]) <= z.radius_km * 1000
    ]
    return min(inside, key=lambda z: z.ha_min, default=None)


def zoned_config(cfg: ScoringConfig, zone: AreaZone | None) -> ScoringConfig:
    """`cfg` with the zone's minimum area, the ideal range starting there, and the zone's density."""
    if zone is None:
        return cfg
    t = cfg.target
    target = Target(
        **{
            **t.model_dump(),
            "ha_min": zone.ha_min,
            "ha_ideal": (min(zone.ha_min, t.ha_ideal[0]), t.ha_ideal[1]),
            "mw_per_ha": zone.mw_per_ha or t.mw_per_ha,
        }
    )
    return cfg.model_copy(update={"target": target})


def zoned_profiles(profiles: ProfilesConfig, zone: AreaZone | None) -> ProfilesConfig:
    """`profiles` with each profile minimum above the zone's lowered to it (the container one is lower).

    A minimum that follows from power (`min_mw`, PSE 100+) stays that power at the zone's density: 100 MW at
    12 MW/ha is 8,3 ha, while the zone's 5 ha would carry only 60 MW.
    """
    if zone is None:
        return profiles

    def minimum(spec: ProfileSpec) -> float:
        if spec.min_mw is None:
            return min(spec.min_area_ha, zone.ha_min)
        return spec.min_mw / zone.mw_per_ha if zone.mw_per_ha else spec.min_area_ha

    specs = {
        name: spec.model_copy(update={"min_area_ha": minimum(spec)})
        for name, spec in profiles.profiles.items()
    }
    return profiles.model_copy(update={"profiles": specs})


def lowest_ha_min(cfg: ScoringConfig, area: BaseGeometry | None) -> float:
    """The lowest minimum any site in `area` can have: the search keeps clusters from this size."""
    lows = [cfg.target.ha_min]
    for z in cfg.area_zones:
        if area is None or area.distance(Point(z.centre_2180)) <= z.radius_km * 1000:
            lows.append(z.ha_min)
    return min(lows)


def split_minimum(cfg: ScoringConfig, area: BaseGeometry) -> float | Callable[[BaseGeometry], float]:
    """Use the same centroid rule for merging cut pieces as for keeping the resulting sites."""
    if lowest_ha_min(cfg, area) == cfg.target.ha_min:
        return cfg.target.ha_min

    def minimum(geom: BaseGeometry) -> float:
        zone = area_zone(cfg, geom)
        return cfg.target.ha_min if zone is None else zone.ha_min

    return minimum
