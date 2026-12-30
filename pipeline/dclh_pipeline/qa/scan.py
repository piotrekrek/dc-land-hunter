"""One streamed pass over `sites` that feeds the `scoring`, `powiaty` and `gpz` reports.

`detail` holds about 15 kB of JSON per site and most of the time goes into unpacking it, so it is unpacked
once (`detail || '{}'` in a subquery the planner may not flatten) and every report counts from the same rows.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, NamedTuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.scoring.level2 import DEPTH, LEGACY_SOIL

# What `powiaty` calls a layer -> the fact that shows it was there for a site.
LAYERS: dict[str, str] = {
    "grid_lines": "dist_line110_km",
    "grid_gpz": "dist_gpz110_km",
    "published_mw": "published_gpz_headroom_mw",
    "planning_path": "planning_path",
    "zoning": "zoning",
    "soil_iii": "soil_class_iii_pct",
    "soil_i_ii": "soil_class_i_ii_pct",
    "flood": "flood_10_or_1_pct",
    "nature": "protected_nature_pct",
    "forest": "forest_pct",
    "mining": "mining_area_pct",
    "housing_distance": "residential_min_m",
    "buildings": "built_up_pct",
    "roads": "dist_public_road_m",
    "fibre": "dist_telecom_node_km",
    "heritage": "on_heritage_register",
    "regional_aid": "psi_aid_pts",
    "heat_network": "dist_heat_network_km",
}

_SCAN = text(
    f"""
    SELECT s.site_id, s.powiat, s.kind, s.excluded, s.score, s.scored_at, s.completeness,
           s.verdict_built, s.verdict_container, s.verdict_pse100,
           -- as `level2.depth_of`: a KIUG soil fact from before `depth` was stored is level 2 as well
           COALESCE((d->>'depth')::int, CASE WHEN {LEGACY_SOIL.replace("detail", "d", 1)}
                                             THEN {DEPTH} ELSE 1 END) AS depth,
           d->'score'->'categories' AS categories,
           d->'score'->'exclusions' AS exclusions,
           jsonb_path_query_first(d, '$.score.items[*] ? (@.key == "grid_n1")') AS n1,
           jsonb_path_query_array(d, '$.score.items[*] ? (@.confidence == "missing").key') AS missing_items,
           f->'independent_110_lines_near' AS lines,
           f->'published_gpz_headroom_mw' AS mw,
           f->'published_gpz' AS gpz,
           d->'level2' AS level2, f->'soil_class_iii_pct'->>'source_id' AS soil_source,
           f->'zoning'->>'source_id' AS zoning_source,
           ARRAY(SELECT k FROM unnest(CAST(:facts AS text[])) k
                 WHERE jsonb_typeof(f->k) = 'object' AND f->k->>'confidence' <> 'missing') AS known,
           s.profiles, s.node_km, s.node2_km,
           CASE WHEN listed THEN f END AS listed_features,
           CASE WHEN listed THEN ST_AsBinary(ST_Centroid(s.geom)) END AS centroid
    FROM sites s,
         LATERAL (SELECT s.detail || '{{}}'::jsonb AS d OFFSET 0) unpacked,
         LATERAL (SELECT d->'features' AS f OFFSET 0) facts,
         LATERAL (SELECT s.kind = 'standard' AND NOT s.excluded AND (
                      s.verdict_built IN ('green', 'yellow') OR s.verdict_container IN ('green', 'yellow')
                      OR s.verdict_pse100 IN ('green', 'yellow')) AS listed) chosen
    """
)


class SiteRow(NamedTuple):
    site_id: str
    powiat: str | None
    kind: str
    excluded: bool
    score: float | None
    scored_at: datetime
    completeness: float | None
    verdict_built: str | None
    verdict_container: str | None
    verdict_pse100: str | None
    depth: int
    categories: list[dict[str, Any]] | None
    exclusions: list[dict[str, Any]] | None
    n1: dict[str, Any] | None
    missing_items: list[str]
    lines: dict[str, Any] | None
    mw: dict[str, Any] | None
    gpz: dict[str, Any] | None
    level2: dict[str, Any] | None
    soil_source: str | None
    zoning_source: str | None
    known: list[str]
    profiles: dict[str, Any] | None
    node_km: float | None
    node2_km: float | None
    listed_features: dict[str, Any] | None  # only for a site green or yellow in some profile
    centroid: bytes | None


def stream_sites(session: Session) -> Iterator[SiteRow]:
    result = session.execute(_SCAN, {"facts": sorted(LAYERS.values())}, execution_options={"yield_per": 1000})
    for row in result:
        yield SiteRow(*row)


@dataclass
class PowiatSites:
    """What the pass counts per powiat."""

    active: int = 0
    excluded: int = 0
    small_active: int = 0
    small_excluded: int = 0
    by_depth: Counter[int] = field(default_factory=Counter)  # active standard sites
    known: Counter[str] = field(default_factory=Counter)  # layer -> active standard sites that have it
    missing_items: Counter[str] = field(default_factory=Counter)

    def add(self, row: SiteRow) -> None:
        if row.kind != "standard":
            self.small_excluded += row.excluded
            self.small_active += not row.excluded
            return
        if row.excluded:
            self.excluded += 1
            return
        self.active += 1
        self.by_depth[row.depth] += 1
        known = set(row.known)
        self.known.update(layer for layer, fact in LAYERS.items() if fact in known)
        self.missing_items.update(row.missing_items)


def by_powiat() -> defaultdict[str, PowiatSites]:
    return defaultdict(PowiatSites)
