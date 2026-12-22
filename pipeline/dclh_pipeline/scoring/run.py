"""One scoring run: candidate sites and loaded layers → scored sites → the `sites` table (brief 5, step 5).

A run replaces the sites of its own powiat only (`write_sites`), so a site that disappeared from that powiat's
input disappears from the list too, while the other powiats keep their rows.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Literal

from shapely import wkb
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline import built_up, station_link
from dclh_pipeline.config import (
    AreaZone,
    ProfilesConfig,
    Pse100,
    ScoringConfig,
    Target,
    load_profiles,
    load_scoring,
)
from dclh_pipeline.model.features import SiteLayers, build_site_features
from dclh_pipeline.model.sites import Site
from dclh_pipeline.profiles import penalty_flags, profile_verdicts
from dclh_pipeline.scoring import history
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.grid60 import Grid60Tier, grid60_tier
from dclh_pipeline.scoring.level2 import carry_level2
from dclh_pipeline.scoring.types import Fact, SiteFeatures, SiteScore
from dclh_pipeline.scoring.zones import area_zone, zoned_config, zoned_profiles

SiteKind = Literal["standard", "small"]


@dataclass(frozen=True)
class ScoredSite:
    site: Site
    features: SiteFeatures
    score: SiteScore
    kind: SiteKind = "standard"  # "small": a plot of up to 2 ha where the grid carries the 60 MW
    grid60: Fact[Grid60Tier] | None = None  # set on small sites only
    zone: AreaZone | None = None  # set on standard sites in an `area_zones` circle (lower minimum area)
    # Search funnel (PLAN.md): 2 once KIUG and KIMPZP were asked about the site, else 1 ("not checked yet").
    depth: int = 1
    deepened_at: datetime | None = (
        None  # when level 2 was done; None at depth 2 means "at this run's scored_at"
    )


def small_site_config(cfg: ScoringConfig) -> ScoringConfig:
    """The scoring config for small plots: their size range replaces the 10 ha minimum and ideal range.

    Their power comes from the grid, not from area × density, so the "below 60 MW" flag does not apply.
    """
    s = cfg.small
    target = Target(
        **{**cfg.target.model_dump(), "ha_min": s.ha_min, "ha_ideal": (s.ha_min, s.ha_max), "mw_min": 0}
    )
    return cfg.model_copy(update={"target": target})


def score_candidates(
    sites: Iterable[Site],
    layers: SiteLayers,
    cfg: ScoringConfig,
    *,
    parcels_as_of: datetime | None = None,
    kind: SiteKind = "standard",
) -> list[ScoredSite]:
    """Compute features and score every site. Excluded sites are kept, to show them greyed out.

    Small sites are scored with `small_site_config` and get their grid tier; one without a tier is dropped.
    A standard site in an area zone is scored with the zone's minimum area and density (`zones.py`).
    """
    out: list[ScoredSite] = []
    small_cfg = small_site_config(cfg)
    for site in sites:
        zone = None if kind == "small" else area_zone(cfg, site.geom)
        scoring = small_cfg if kind == "small" else zoned_config(cfg, zone)
        features = build_site_features(site, layers, scoring, parcels_as_of=parcels_as_of)
        tier = grid60_tier(features, cfg) if kind == "small" else None
        if kind == "small" and tier is None:
            continue
        out.append(ScoredSite(site, features, score_site(features, scoring), kind, tier, zone))
    return sorted(out, key=lambda s: s.site.site_id)


def to_jsonable(value: Any) -> Any:
    """Dataclasses, enums and datetimes as plain JSON values (enums by value, datetimes as ISO 8601)."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    return value


_INSERT = text(
    """
    INSERT INTO sites (
        site_id, powiat, zone_id, parcel_ids, area_ha, compactness, estimated_mw, score, upside_score,
        completeness, excluded, grid_badge, large_campus, split_suggested, flags, detail, scored_at, geom,
        profiles, verdict_built, verdict_container, kind, grid60, dist_node_km,
        node_osm_id, node_km, node2_osm_id, node2_km, verdict_pse100, built_up_confirmed
    ) VALUES (
        :site_id, :powiat, :zone_id, :parcel_ids, :area_ha, :compactness, :estimated_mw, :score,
        :upside_score, :completeness, :excluded, :grid_badge, :large_campus, :split_suggested, :flags,
        CAST(:detail AS jsonb),
        :scored_at, ST_SetSRID(ST_GeomFromWKB(:wkb), 2180),
        CAST(:profiles AS jsonb), :verdict_built, :verdict_container, :kind, :grid60, :dist_node_km,
        :node_osm_id, :node_km, :node2_osm_id, :node2_km, :verdict_pse100, :built_up_confirmed
    )
    """
)


def _row(
    item: ScoredSite,
    scored_at: datetime,
    powiat: str,
    profiles: ProfilesConfig,
    stations: station_link.StationRow,
    rules: Pse100,
    built_up_at: str | None = None,
) -> dict[str, Any]:
    """`built_up_at`: when a report that this land is built up was confirmed; such a site is held."""
    s, sc = item.site, item.score
    verdicts = profile_verdicts(
        item.features,
        zoned_profiles(profiles, item.zone),
        penalty_flags(item.score.exclusions),
        station_link.distances(stations, rules),
    )
    score, profiles_json = to_jsonable(sc), to_jsonable(verdicts)
    if built_up_at is not None:
        score = built_up.hold_score(score, built_up_at)
        profiles_json = built_up.hold_profiles(profiles_json, built_up_at)
    detail = {"score": score, "features": to_jsonable(item.features), "depth": item.depth}
    if item.depth >= 2:
        detail["deepened_at"] = (item.deepened_at or scored_at).isoformat()
    node = item.features.dist_node_220_400_km
    if item.grid60 is not None:
        detail["grid60"] = to_jsonable(item.grid60)
    return {
        "site_id": s.site_id,
        "powiat": powiat,
        "zone_id": s.zone_id,
        "parcel_ids": list(s.parcel_ids),
        "area_ha": s.area_ha,
        "compactness": s.compactness,
        "estimated_mw": sc.estimated_mw if sc.estimated_mw is not None else s.estimated_mw,
        "score": score["score"],
        "upside_score": score["upside_score"],
        "completeness": sc.completeness,
        "excluded": score["excluded"],
        "built_up_confirmed": built_up_at is not None,
        "grid_badge": sc.grid_badge.value,
        "large_campus": sc.large_campus,
        "split_suggested": sc.split_suggested,
        "flags": sc.flags_pl,
        "detail": json.dumps(detail, ensure_ascii=False),
        "scored_at": scored_at,
        "wkb": wkb.dumps(s.geom),
        "profiles": json.dumps(profiles_json, ensure_ascii=False),
        "verdict_built": profiles_json["built"]["category"],
        "verdict_container": profiles_json["container"]["category"],
        "verdict_pse100": profiles_json["pse100"]["category"],
        **stations._asdict(),
        "kind": item.kind,
        "grid60": item.grid60.value.value if item.grid60 else None,
        # A column copy of the fact for the `max_node_km` list filter (migration 0022): the JSON is too slow.
        "dist_node_km": None if node is None else node.value,
    }


def write_sites(
    session: Session,
    scored: Sequence[ScoredSite],
    *,
    scored_at: datetime,
    powiat: str,
    profiles: ProfilesConfig | None = None,
) -> int:
    """Replace the sites of one powiat with this run's results; other powiats are kept.

    Runs inside the caller's transaction. What changed against the old rows goes to `site_history` first
    (`history.record`), in the same transaction.
    """
    rows: list[dict[str, Any]] = []
    if scored:
        # A re-search keeps the soil and KIMPZP answers of a site whose parcel set is unchanged.
        scored = carry_level2(session, list(scored), powiat, load_scoring())
        profiles = profiles or load_profiles()
        stations = station_link.for_geometries(session, [wkb.dumps(item.site.geom) for item in scored])
        rules = load_scoring().pse100
        reports = built_up.confirmed_reports(session, powiat)
        rows = [
            _row(
                item,
                scored_at,
                powiat,
                profiles,
                st,
                rules,
                built_up.confirmed_at(reports, item.site.parcel_ids, item.site.area_ha),
            )
            for item, st in zip(scored, stations, strict=True)
        ]
    history.record(session, rows, powiat=powiat, scored_at=scored_at)
    session.execute(text("DELETE FROM sites WHERE powiat = :powiat"), {"powiat": powiat})
    if rows:
        session.execute(_INSERT, rows)
    return len(scored)
