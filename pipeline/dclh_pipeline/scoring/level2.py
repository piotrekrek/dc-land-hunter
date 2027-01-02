"""Level 2 of the search funnel (PLAN.md, "Search funnel"): the facts KIUG (soil) and KIMPZP add.

A search samples them for the sites it keeps (`inline`) or leaves them to the `deepen` job (`deferred`).
Either way the same patch is applied to a site's features, so a deepened site looks like a sampled one. "Not
checked yet" is no fact at all (missing soil scores neutral and never blocks a verdict); a site whose parcel
set is unchanged keeps its level-2 facts when its powiat is searched again (`carry_level2`).
"""

from __future__ import annotations

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import pandas as pd
from shapely.geometry.base import BaseGeometry
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.config import ScoringConfig
from dclh_pipeline.model.features import ZoningLayer, zoning_fact
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.profiles import features_from_detail
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.rating import small_site_config
from dclh_pipeline.scoring.types import PATH_MPZP_IN_FORCE, Fact, SiteFeatures
from dclh_pipeline.scoring.zones import zoned_config

if TYPE_CHECKING:
    from dclh_pipeline.scoring.run import ScoredSite

KIUG, KIMPZP = "kiug", "kimpzp"
LAYERS = (KIUG, KIMPZP)
DEPTH = 2  # `detail.depth` of a site that KIUG and KIMPZP have been asked about
# A search stored `soil_class_iii_pct` from KIUG before `detail.depth` existed: such a site is at level 2 too.
LEGACY_SOIL = "detail -> 'features' -> 'soil_class_iii_pct' ->> 'source_id' = 'kiug'"


# --- what came of asking (`detail.level2`) ----------------


class Outcome(StrEnum):
    """What one service answered about one site. Only `ERROR` and `PARTIAL` are worth asking again soon."""

    OK = "ok"  # every point answered, "no plan here" included
    PARTIAL = "partial"  # some points answered, some requests failed
    NO_COVERAGE = (
        "no_coverage"  # the service works and has no such data here (the powiat does not publish it)
    )
    UNREADABLE = "unreadable"  # it answered with something we cannot read (a raster plan)
    ERROR = "error"  # no answer at all


RETRY = (Outcome.ERROR, Outcome.PARTIAL)
RETRY_AFTER = timedelta(days=3)  # at 1 request per second a failing service must not eat every night
KIUG_ANSWERED, KIMPZP_ANSWERED = frozenset({"parcel"}), frozenset({"plan", "no_plan"})


def site_outcomes(answers: pd.DataFrame, answered: AbstractSet[str]) -> dict[str, Outcome]:
    """The outcome per site of the point answers of `kiug` or `kimpzp` (columns `key`, `status`)."""
    out: dict[str, Outcome] = {}
    for key, statuses in answers.groupby("key")["status"]:
        seen = set(statuses)
        failed = "error" in seen
        if seen & answered:
            out[str(key)] = Outcome.PARTIAL if failed else Outcome.OK
        elif failed:
            out[str(key)] = Outcome.ERROR
        else:
            out[str(key)] = Outcome.UNREADABLE if "unparsed" in seen else Outcome.NO_COVERAGE
    return out


def outcome_of(record: Mapping[str, Any] | None, layer: str, *, depth: int, source: str | None) -> str:
    """One service's outcome for a stored site. `source` is the source of the fact it holds: a site asked
    before outcomes were kept has only that as proof of an answer."""
    one = (record or {}).get(layer)
    if one is not None:
        return str(one["outcome"])
    if depth < DEPTH:
        return "never_asked"
    return "answered_before_records" if source == layer else "no_record"


def updated_record(
    old: Mapping[str, Any] | None, asked: Mapping[str, Outcome], now: datetime
) -> dict[str, dict[str, Any]]:
    """`detail.level2` after asking: per service the last outcome, when it was asked, when it last answered.

    A failure moves `asked_at` only, so `ok_at` stays the date of the data the site holds.
    """
    record = {k: dict(v) for k, v in (old or {}).items()}
    for layer, outcome in asked.items():
        ok_at = (record.get(layer) or {}).get("ok_at")
        if outcome not in RETRY:
            ok_at = now.isoformat()
        record[layer] = {"outcome": outcome.value, "asked_at": now.isoformat(), "ok_at": ok_at}
    return record


def due_layers(detail: Mapping[str, Any], fresh: datetime, retry: datetime) -> tuple[str, ...]:
    """The services to ask about a stored site. `STALE_SQL` is the same rule in SQL.

    A service that failed is due once `retry` (now - `RETRY_AFTER`) has passed, any other once its answer is
    older than `fresh`. A site from before outcomes were kept has one date for both.
    """
    record = detail.get("level2")
    if record is None:
        _, at = depth_of(dict(detail))
        return LAYERS if at is None or datetime.fromisoformat(at) < fresh else ()
    return tuple(layer for layer in LAYERS if _due(record.get(layer), fresh, retry))


def _due(one: Mapping[str, Any] | None, fresh: datetime, retry: datetime) -> bool:
    if one is None:
        return True
    limit = retry if one["outcome"] in RETRY else fresh
    return datetime.fromisoformat(one["asked_at"]) < limit


# True when `due_layers` is not empty. Parameters `:fresh` and `:retry`, both timestamptz.
STALE_SQL = f"""
    CASE WHEN s.detail -> 'level2' IS NULL THEN COALESCE(
        CAST(COALESCE(s.detail ->> 'deepened_at',
                      s.detail -> 'features' -> 'soil_class_iii_pct' ->> 'as_of') AS timestamptz) < :fresh,
        true)
    ELSE EXISTS (
        SELECT 1 FROM unnest(ARRAY['{KIUG}', '{KIMPZP}']) layer
        WHERE COALESCE(
            CAST(s.detail -> 'level2' -> layer ->> 'asked_at' AS timestamptz)
                < CASE WHEN s.detail -> 'level2' -> layer ->> 'outcome' IN ('error', 'partial')
                       THEN CAST(:retry AS timestamptz) ELSE :fresh END,
            true))
    END"""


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
    old = {
        r.site_id: r
        for r in session.execute(
            text(
                f"""
                SELECT site_id, detail ->> 'deepened_at' AS deepened_at, detail -> 'level2' AS record,
                       detail -> 'features' -> 'soil_class_iii_pct' AS soil,
                       detail -> 'features' -> 'zoning' AS zoning
                FROM sites
                WHERE (powiat = :powiat OR joined_powiats @> ARRAY[:powiat])
                  AND (detail ->> 'depth' = '{DEPTH}' OR (detail -> 'depth' IS NULL AND {LEGACY_SOIL}))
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
            # With a record the date is missing on purpose: neither service has answered in full yet.
            stored.soil_class_iii_pct.as_of.isoformat()
            if before.record is None
            and stored.soil_class_iii_pct is not None
            and stored.soil_class_iii_pct.as_of is not None
            else None
        )
        out.append(
            replace(
                item,
                features=features,
                score=score_site(features, scoring),
                depth=DEPTH,
                deepened_at=None if deepened_at is None else datetime.fromisoformat(deepened_at),
                level2=before.record,
            )
        )
    return out
