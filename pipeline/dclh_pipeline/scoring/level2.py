"""Level 2 of the search funnel (PLAN.md, "Search funnel"): the facts KIUG (soil) and KIMPZP add.

A search samples them for the sites it keeps (`inline`) or leaves them to the `deepen` job (`deferred`).
Either way the same patch is applied to a site's features, so a deepened site looks like a sampled one. "Not
checked yet" is no fact at all (missing soil scores neutral and never blocks a verdict); a site whose parcel
set is unchanged keeps its level-2 facts when its powiat is searched again (`carry_level2`).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

from shapely.geometry.base import BaseGeometry
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.config import ScoringConfig
from dclh_pipeline.model.features import ZoningLayer, zoning_fact
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.profiles import features_from_detail
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.types import PATH_MPZP_IN_FORCE, Fact, SiteFeatures
from dclh_pipeline.scoring.zones import zoned_config

if TYPE_CHECKING:
    from dclh_pipeline.scoring.run import ScoredSite

KIMPZP = "kimpzp"
DEPTH = 2  # `detail.depth` of a site that KIUG and KIMPZP have been asked about
# A search stored `soil_class_iii_pct` from KIUG before `detail.depth` existed: such a site is at level 2 too.
_LEGACY_SOIL = "detail -> 'features' -> 'soil_class_iii_pct' ->> 'source_id' = 'kiug'"


def with_level2(
    features: SiteFeatures, *, soil: Fact[float] | None, zoning: Fact[Any] | None
) -> SiteFeatures:
    """`features` with the KIUG soil share and a KIMPZP zoning fact (each only when given).

    `zoning` must be a fact that came from KIMPZP; the caller passes None for "no plan answered", which keeps
    the zoning of the RU layers. A KIMPZP plan also makes the planning path "MPZP in force", as in a search
    (`planning_facts(mpzp_from_kimpzp=True)`), when the site has a planning path at all.
    """
    changes: dict[str, Fact[Any]] = {}
    if soil is not None:
        changes["soil_class_iii_pct"] = soil
    if zoning is not None:
        changes["zoning"] = zoning
        path = features.planning_path
        if path is not None:
            changes["planning_path"] = Fact(
                PATH_MPZP_IN_FORCE, path.source_id, path.as_of, Confidence.ESTIMATED
            )
    return replace(features, **changes) if changes else features


def depth_of(detail: dict[str, Any]) -> tuple[int, str | None]:
    """(depth, deepened_at as stored) of a site's `detail` JSON.

    A site stored before `detail.depth` existed counts as level 2 when it holds a KIUG soil fact (its `as_of`
    stands in for the date); anything else is level 1, "not checked yet".
    """
    if detail.get("depth") is not None:
        return int(detail["depth"]), detail.get("deepened_at")
    soil = (detail.get("features") or {}).get("soil_class_iii_pct")
    if soil is not None and soil.get("source_id") == "kiug":
        return DEPTH, soil.get("as_of")
    return 1, None


def kimpzp_zoning(geom: BaseGeometry, layer: ZoningLayer | None) -> Fact[Any] | None:
    """The zoning fact the KIMPZP layer gives a site, or None when no plan was answered for it.

    `zoning_fact` returns an "unknown, missing" fact of the layer's source when the layer has no zone over the
    site; that must not replace the zoning the RU layers gave, so only a real plan counts.
    """
    if layer is None:
        return None
    fact = zoning_fact(geom, [layer], None)
    if fact is None or fact.source_id != KIMPZP or fact.confidence is Confidence.MISSING:
        return None
    return fact


def carry_level2(
    session: Session, scored: list[ScoredSite], powiat: str, cfg: ScoringConfig
) -> list[ScoredSite]:
    """Give each re-searched site that was deepened before its old soil and KIMPZP zoning, and rescore it.

    Same `site_id` means the same parcel set, so the answers still describe this land; a changed site loses
    them (it is different land) and is deepened again when it qualifies. Only sites without level-2 facts of
    their own are touched: a search that sampled them has fresher answers.
    """
    from dclh_pipeline.scoring.run import small_site_config  # run.py imports this module

    old = {
        r.site_id: r
        for r in session.execute(
            text(
                f"""
                SELECT site_id, detail ->> 'deepened_at' AS deepened_at,
                       detail -> 'features' -> 'soil_class_iii_pct' AS soil,
                       detail -> 'features' -> 'zoning' AS zoning
                FROM sites
                WHERE powiat = :powiat
                  AND (detail ->> 'depth' = '{DEPTH}' OR (detail -> 'depth' IS NULL AND {_LEGACY_SOIL}))
                """
            ),
            {"powiat": powiat},
        )
    }
    if not old:
        return scored
    small_cfg = small_site_config(cfg)
    out = []
    for item in scored:
        before = old.get(item.site.site_id)
        if before is None or item.depth >= DEPTH:
            out.append(item)
            continue
        stored = features_from_detail({"soil_class_iii_pct": before.soil, "zoning": before.zoning})
        kimpzp = stored.zoning if stored.zoning is not None and stored.zoning.source_id == KIMPZP else None
        features = with_level2(item.features, soil=stored.soil_class_iii_pct, zoning=kimpzp)
        scoring = small_cfg if item.kind == "small" else zoned_config(cfg, item.zone)
        deepened_at = before.deepened_at or (
            stored.soil_class_iii_pct.as_of.isoformat()
            if stored.soil_class_iii_pct is not None and stored.soil_class_iii_pct.as_of is not None
            else None
        )
        out.append(
            replace(
                item,
                features=features,
                score=score_site(features, scoring),
                depth=DEPTH,
                deepened_at=None if deepened_at is None else datetime.fromisoformat(deepened_at),
            )
        )
    return out
