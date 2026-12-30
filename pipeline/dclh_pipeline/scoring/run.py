"""One scoring run: candidate sites and loaded layers → scored sites → the `sites` table (brief 5, step 5).

A run replaces the sites of its own powiat only (`write_sites`), so a site that disappeared from that powiat's
input disappears from the list too, while the other powiats keep their rows.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from shapely import wkb
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline import built_up, station_link
from dclh_pipeline.config import (
    AreaZone,
    ProfilesConfig,
    ScoringConfig,
    load_profiles,
    load_scoring,
)
from dclh_pipeline.model.features import SiteLayers, build_site_features
from dclh_pipeline.model.joining import Piece
from dclh_pipeline.model.sites import Site
from dclh_pipeline.scoring import history, joined_sites
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.grid60 import Grid60Tier, grid60_tier
from dclh_pipeline.scoring.level2 import carry_level2
from dclh_pipeline.scoring.rating import (
    SiteRules,
    rate_profiles,
    score_columns,
    small_site_config,
    to_jsonable,
    verdict_columns,
)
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
    # Set on a site joined across a powiat border (`model/joining.py`): its powiats, the largest share first.
    powiats: tuple[str, ...] = ()
    # Search funnel (PLAN.md): 2 once KIUG and KIMPZP were asked about the site, else 1 ("not checked yet").
    depth: int = 1
    deepened_at: datetime | None = (
        None  # when level 2 was done; None at depth 2 means "at this run's scored_at"
    )
    level2: dict[str, Any] | None = None  # `detail.level2` carried over (`level2.updated_record`)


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


_INSERT = text(
    """
    INSERT INTO sites (
        site_id, powiat, zone_id, parcel_ids, area_ha, compactness, estimated_mw, score, upside_score,
        completeness, excluded, grid_badge, large_campus, split_suggested, flags, detail, scored_at, geom,
        profiles, verdict_built, verdict_container, kind, grid60, dist_node_km,
        node_osm_id, node_km, node2_osm_id, node2_km, verdict_pse100, built_up_confirmed,
        joined_powiats, joined_into
    ) VALUES (
        :site_id, :powiat, :zone_id, :parcel_ids, :area_ha, :compactness, :estimated_mw, :score,
        :upside_score, :completeness, :excluded, :grid_badge, :large_campus, :split_suggested, :flags,
        CAST(:detail AS jsonb),
        :scored_at, ST_SetSRID(ST_GeomFromWKB(:wkb), 2180),
        CAST(:profiles AS jsonb), :verdict_built, :verdict_container, :kind, :grid60, :dist_node_km,
        :node_osm_id, :node_km, :node2_osm_id, :node2_km, :verdict_pse100, :built_up_confirmed,
        :joined_powiats, :joined_into
    )
    """
)


def _row(
    item: ScoredSite,
    scored_at: datetime,
    powiat: str,
    profiles: ProfilesConfig,
    stations: station_link.StationRow,
    scoring: ScoringConfig,
    built_up_at: str | None = None,
) -> dict[str, Any]:
    """`built_up_at`: when a report that this land is built up was confirmed; such a site is held."""
    s, sc = item.site, item.score
    verdicts = rate_profiles(
        item.features,
        sc.exclusions,
        SiteRules(scoring, zoned_profiles(profiles, item.zone)),
        station_link.distances(stations, scoring.pse100),
    )
    columns = built_up.hold_columns(score_columns(sc) | verdict_columns(verdicts), built_up_at)
    score = json.loads(columns.pop("score_json"))  # part of `detail` here
    detail = {"score": score, "features": to_jsonable(item.features), "depth": item.depth}
    if item.level2 is not None:
        detail["level2"] = item.level2
        if item.deepened_at is not None:
            detail["deepened_at"] = item.deepened_at.isoformat()
    elif item.depth >= 2:
        detail["deepened_at"] = (item.deepened_at or scored_at).isoformat()
    node = item.features.dist_node_220_400_km
    if item.grid60 is not None:
        detail["grid60"] = to_jsonable(item.grid60)
    return {
        "site_id": s.site_id,
        "powiat": item.powiats[0] if item.powiats else powiat,
        "joined_powiats": list(item.powiats) or None,
        "joined_into": None,
        "zone_id": s.zone_id,
        "parcel_ids": list(s.parcel_ids),
        "area_ha": s.area_ha,
        "compactness": s.compactness,
        **columns,
        "built_up_confirmed": built_up_at is not None,
        "estimated_mw": sc.estimated_mw if sc.estimated_mw is not None else s.estimated_mw,
        "detail": json.dumps(detail, ensure_ascii=False),
        "scored_at": scored_at,
        "wkb": wkb.dumps(s.geom),
        **stations._asdict(),
        "kind": item.kind,
        "grid60": item.grid60.value.value if item.grid60 else None,
        # A column copy of the fact for the `max_node_km` list filter (migration 0022): the JSON is too slow.
        "dist_node_km": None if node is None else node.value,
    }


def _without_taken(
    session: Session, scored: Sequence[ScoredSite], powiat: str, pieces: Sequence[Piece]
) -> Sequence[ScoredSite]:
    """Leave out a joined site whose land across the border another search changed or took meanwhile."""
    others = {t for s in scored for t in s.powiats} - {powiat}
    if not others:
        return scored
    here = {pid for p in pieces for pid in p.parcel_ids} | joined_sites.still_free(session, powiat, others)
    return [s for s in scored if not s.powiats or here.issuperset(s.site.parcel_ids)]


def write_sites(
    session: Session,
    scored: Sequence[ScoredSite],
    *,
    scored_at: datetime,
    powiat: str,
    profiles: ProfilesConfig | None = None,
    pieces: Sequence[Piece] | None = None,
) -> int:
    """Replace the sites of one powiat with this run's results; other powiats are kept.

    A site joined across a border (`ScoredSite.powiats`) belongs to all its powiats: a search of any of them
    replaces it. Its parts stay stored, excluded, on both sides (`joined_sites.py`). `pieces`: this powiat's
    clusters along its border, kept for the neighbours' searches (None: joining is off).

    Runs inside the caller's transaction. What changed against the old rows goes to `site_history` first
    (`history.record`), in the same transaction.
    """
    rows: list[dict[str, Any]] = []
    neighbours = joined_sites.partners(session, powiat)
    scored = _without_taken(session, scored, powiat, pieces or ())
    if scored:
        # A re-search keeps the soil and KIMPZP answers of a site whose parcel set is unchanged.
        scored = carry_level2(session, list(scored), powiat, load_scoring())
        profiles = profiles or load_profiles()
        stations = station_link.for_geometries(session, [wkb.dumps(item.site.geom) for item in scored])
        scoring = load_scoring()
        # A joined site reaches into other powiats, so then the reports of all of them count.
        reports = built_up.confirmed_reports(session, None if any(s.powiats for s in scored) else powiat)
        rows = [
            _row(
                item,
                scored_at,
                powiat,
                profiles,
                st,
                scoring,
                built_up.confirmed_at(reports, item.site.parcel_ids, item.site.area_ha),
            )
            for item, st in zip(scored, stations, strict=True)
        ]
    joined = [r for r in rows if r["joined_powiats"]]
    rows = joined + [joined_sites.hide_part(r, joined) for r in rows if not r["joined_powiats"]]
    history.record(session, rows, powiat=powiat, scored_at=scored_at)
    session.execute(
        text(
            "DELETE FROM sites WHERE joined_powiats @> ARRAY[:powiat] "
            "OR (powiat = :powiat AND joined_powiats IS NULL)"
        ),
        {"powiat": powiat},
    )
    if rows:
        session.execute(_INSERT, rows)
    joined_sites.store_pieces(session, powiat, pieces or ())
    neighbours |= {t for r in joined for t in r["joined_powiats"]} - {powiat}
    joined_sites.sync_parts(session, neighbours, joined, scored_at)
    return len(scored)
