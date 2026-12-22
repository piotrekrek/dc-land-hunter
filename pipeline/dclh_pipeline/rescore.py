"""Fill `dist_telecom_node_km` on every stored site and move its score by that fact alone (no new search).

A search computes every fact, but the nightly run reaches each powiat only every few weeks. When the UKE fibre
node layer arrives (`dclh fetch uke`), this backfills the one fact from the stored site geometry.

The stored scores were computed by the rules of their search day, and some rules have changed since (on
20.11.2026 about one site in five would move on `grid_node` alone). A full rescore would slip those changes
in unannounced, so only the telecom effect is applied: the site is scored twice by today's rules, with and
without the new distance, and the difference is added to the stored score, upside and completeness. In
`detail.score` only the `conn_telecom` item and the connectivity category change. Running it again changes
nothing unless the node layer changed. The next search of the powiat rescores everything as usual.

When the telecom thresholds change, `previous` names the old ones: the site is then scored by the old and the
new thresholds (both with the distance), and the difference is added. A site whose stored telecom item already
has the new points is left as it is, so a second run with the same `previous` changes nothing.

Nothing goes to `site_history`: the site did not change, a data source was added, and 225k score changes would
bury the weekly "what changed" feed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Any

from shapely import wkb
from shapely.geometry.base import BaseGeometry
from sqlalchemy import text

from dclh_pipeline import built_up
from dclh_pipeline.config import ProfilesConfig, ScoringConfig, load_profiles, load_scoring, load_sources
from dclh_pipeline.db import session_scope
from dclh_pipeline.model.features import Layer, airport_facts, telecom_node_km_fact
from dclh_pipeline.powiat_search import OUTSIDE_AOI_KEY
from dclh_pipeline.profiles import StationDistances, features_from_detail, penalty_flags, profile_verdicts
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.run import small_site_config, to_jsonable
from dclh_pipeline.scoring.types import SiteScore
from dclh_pipeline.scoring.zones import area_zone, zoned_config, zoned_profiles
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.airports import airport_layer
from dclh_pipeline.sources.uke import telecom_node_layer

PAGE = 2000  # sites per page and transaction
KEY, CATEGORY = "conn_telecom", "connectivity"

_UPDATE = text(
    """
    UPDATE sites SET
        score = :score, upside_score = :upside_score, completeness = :completeness,
        detail = jsonb_set(jsonb_set(detail, '{score}', CAST(:score_json AS jsonb)),
                           '{features}', CAST(:features_json AS jsonb)),
        profiles = CAST(:profiles AS jsonb), verdict_built = :verdict_built,
        verdict_container = :verdict_container, verdict_pse100 = :verdict_pse100
    WHERE site_id = :site_id
    """
)


def patch_site(
    stored_features: dict[str, Any],
    stored_score: dict[str, Any],
    geom: BaseGeometry,
    layer: Layer,
    cfg: ScoringConfig,
    profiles: ProfilesConfig,
    previous: ScoringConfig | None = None,
    stations: StationDistances | None = None,
) -> dict[str, Any]:
    """The new stored values of one site: features with the node distance, the score moved by its effect.

    `previous`: the rules the stored telecom item was scored by, when only its thresholds changed since.
    `stations`: the site's PSE stations, so the PSE 100+ verdict is kept in step.
    """
    built_up_at = built_up.held_at(
        stored_score
    )  # a confirmed "Teren zabudowany" report: patch what is below it
    stored_score = built_up.release_score(stored_score)
    base = features_from_detail(stored_features)
    features = replace(base, dist_telecom_node_km=telecom_node_km_fact(geom, layer))
    after = score_site(features, cfg)
    new_item = next(to_jsonable(i) for i in after.items if i.key == KEY)
    old_item = next((i for i in stored_score["items"] if i["key"] == KEY), None)
    if previous is not None and old_item is not None and _same_points(old_item, new_item):
        previous = None  # already on the new thresholds: compare like with like, so the delta is zero
    before = score_site(base, previous) if previous is not None else score_site(base, cfg)
    score = dict(stored_score)
    for name in ("score", "upside_score"):
        score[name] = _clip(stored_score[name] + getattr(after, name) - getattr(before, name), 0.0, 100.0)
    score["upside_score"] = max(score["upside_score"], score["score"])
    score["completeness"] = _clip(
        stored_score["completeness"] + after.completeness - before.completeness, 0.0, 1.0
    )
    items = [i for i in stored_score["items"] if i["key"] != KEY]
    at = next((n for n, i in enumerate(stored_score["items"]) if i["key"] == KEY), len(items))
    score["items"] = [*items[:at], new_item, *items[at:]]
    score["categories"] = [_moved(c, before, after) for c in stored_score["categories"]]
    verdicts = profile_verdicts(
        features, profiles, penalty_flags(stored_score.get("exclusions", [])), stations
    )
    verdicts_json = to_jsonable(verdicts)
    if built_up_at is not None:
        score = built_up.hold_score(score, built_up_at)
        verdicts_json = built_up.hold_profiles(verdicts_json, built_up_at)
    return {
        "score": score["score"],
        "upside_score": score["upside_score"],
        "completeness": score["completeness"],
        "score_json": json.dumps(score, ensure_ascii=False),
        "features_json": json.dumps(to_jsonable(features), ensure_ascii=False),
        "profiles": json.dumps(verdicts_json, ensure_ascii=False),
        "verdict_built": verdicts_json["built"]["category"],
        "verdict_container": verdicts_json["container"]["category"],
        "verdict_pse100": verdicts_json["pse100"]["category"] if "pse100" in verdicts_json else None,
    }


def _moved(category: dict[str, Any], before: SiteScore, after: SiteScore) -> dict[str, Any]:
    if category["category"] != CATEGORY:
        return category
    old = next(c for c in before.categories if c.category == CATEGORY)
    new = next(c for c in after.categories if c.category == CATEGORY)
    return category | {
        "points": category["points"] + new.points - old.points,
        "upside_points": category["upside_points"] + new.upside_points - old.upside_points,
    }


def _same_points(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(abs(a[k] - b[k]) < 1e-9 for k in ("points", "upside_points"))


def with_telecom_thresholds(cfg: ScoringConfig, full_km: float, zero_km: float) -> ScoringConfig:
    """`cfg` with other telecom thresholds: the rules a site was scored by before they changed."""
    conn = cfg.connectivity.model_copy(
        update={"telecom_node_km_full": full_km, "telecom_node_km_zero": zero_km}
    )
    return cfg.model_copy(update={"connectivity": conn})


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def rescore_telecom(previous: tuple[float, float] | None = None) -> int:
    """Backfill the fibre node distance on every stored site. Returns the number of sites.

    `previous`: the old (full, zero) telecom thresholds in km, after a threshold change.
    Raises when no good `uke` snapshot exists, so a missing layer never wipes a distance a search stored.
    """
    layer = telecom_node_layer(SnapshotStore(get_settings().raw_dir), load_sources().get("uke"))
    if layer is None:
        raise ValueError("no good uke snapshot; run `dclh fetch uke` first")
    cfg, profiles = load_scoring(), load_profiles()
    rules = cfg.pse100
    small_cfg = small_site_config(cfg)
    old = old_small = None
    if previous is not None:
        old, old_small = (with_telecom_thresholds(c, *previous) for c in (cfg, small_cfg))
    done, last = 0, ""
    while True:
        with session_scope() as session:
            rows = session.execute(
                text(
                    "SELECT site_id, kind, detail -> 'features', detail -> 'score', ST_AsBinary(geom), "
                    "node_km, node2_km "
                    "FROM sites WHERE site_id > :last ORDER BY site_id LIMIT :n"
                ),
                {"last": last, "n": PAGE},
            ).all()
            updates = []
            for site_id, kind, features, score, geom, node_km, node2_km in rows:
                shape = wkb.loads(bytes(geom))
                zone = None if kind == "small" else area_zone(cfg, shape)
                site_cfg = small_cfg if kind == "small" else zoned_config(cfg, zone)
                site_old = old_small if kind == "small" else (old and zoned_config(old, zone))
                site_profiles = zoned_profiles(profiles, zone)
                stations = StationDistances(
                    rules.max_km, node_km is not None, node_km, node2_km, rules.min_stations
                )
                patch = patch_site(features, score, shape, layer, site_cfg, site_profiles, site_old, stations)
                updates.append({"site_id": site_id} | patch)
            if updates:
                session.execute(_UPDATE, updates)
        if not rows:
            break
        done, last = done + len(rows), rows[-1][0]
    return done


# --- Full rescore: today's rules on every stored site -------------------------------------------------------
#
# `rescore-telecom` above deliberately keeps older rules' points. A full rescore is the owner's explicit
# choice to bring every stored score up to today's rules from the stored features, without a new search
# (owner decision 07.12.2026: stale "Duży kampus" flags from before 12.11, the grid_node drift, B1's
# wording). Features, profile verdicts (which `dclh reprofile` may have refreshed beyond the stored
# features) and `scored_at` are kept; only the score columns and `detail.score` change. Nothing goes to
# `site_history`, for the reason given above.

_FULL_UPDATE = text(
    """
    UPDATE sites SET
        score = :score, upside_score = :upside_score, completeness = :completeness, excluded = :excluded,
        grid_badge = :grid_badge, large_campus = :large_campus, split_suggested = :split_suggested,
        flags = :flags, estimated_mw = COALESCE(:estimated_mw, estimated_mw),
        detail = jsonb_set(detail, '{score}', CAST(:score_json AS jsonb))
    WHERE site_id = :site_id
    """
)

MOVED = 0.005  # a score change below this is float noise, not a change


@dataclass
class RescoreStats:
    sites: int = 0
    changed: int = 0
    score_before: float = 0.0  # sums; divide by `sites` for the mean
    score_after: float = 0.0
    large_campus_before: int = 0
    large_campus_after: int = 0
    excluded_before: int = 0
    excluded_after: int = 0
    fell_below_60: int = 0
    rose_to_60: int = 0
    written: int = 0  # sites whose stored score detail differs (wording included), the only ones written

    def add(self, old: tuple[float, bool, bool], new: dict[str, Any]) -> None:
        score, large, excluded = old
        self.sites += 1
        self.score_before += score
        self.score_after += new["score"]
        self.large_campus_before += large
        self.large_campus_after += new["large_campus"]
        self.excluded_before += excluded
        self.excluded_after += new["excluded"]
        if abs(new["score"] - score) >= MOVED or large != new["large_campus"] or excluded != new["excluded"]:
            self.changed += 1
        self.fell_below_60 += score >= 60 > new["score"]
        self.rose_to_60 += new["score"] >= 60 > score


def rescored_row(
    stored_features: dict[str, Any], cfg: ScoringConfig, stored_score: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The score columns of one stored site, recomputed by `cfg` from its stored features.

    The "outside the search area" exclusion is not a scoring rule: the planner adds it to the stored score
    (`hide_sites_outside_aoi`), so it is carried over from `stored_score`. Without it a rescore would put
    every site east of the Vistula back on the lists. The hold of a confirmed "Teren zabudowany"
    report is kept the same way.
    """
    sc = score_site(features_from_detail(stored_features), cfg)
    detail = to_jsonable(sc)
    hidden = [e for e in (stored_score or {}).get("exclusions", []) if e["key"] == OUTSIDE_AOI_KEY]
    detail["exclusions"] += hidden
    built_up_at = built_up.held_at(stored_score)
    if built_up_at is not None:
        detail = built_up.hold_score(detail, built_up_at)
    return {
        "score": detail["score"],
        "upside_score": detail["upside_score"],
        "completeness": sc.completeness,
        "excluded": sc.excluded or bool(hidden) or built_up_at is not None,
        "grid_badge": sc.grid_badge.value,
        "large_campus": sc.large_campus,
        "split_suggested": sc.split_suggested,
        "flags": sc.flags_pl,
        "estimated_mw": sc.estimated_mw,
        "score_json": json.dumps(detail, ensure_ascii=False),
    }


def needs_write(stored_score: Any, new: dict[str, Any], old: tuple[float, bool, bool]) -> bool:
    """True when the stored score detail or columns differ from the rescored ones; a rerun writes nothing."""
    score, large, excluded = old
    return (
        stored_score != json.loads(new["score_json"])
        or abs(new["score"] - score) >= MOVED
        or (large, excluded) != (new["large_campus"], new["excluded"])
    )


def rescore_all(*, dry_run: bool, limit: int | None = None) -> RescoreStats:
    """Rescore every stored site by today's rules from its stored features.

    `dry_run`: count what would change, write nothing. `limit`: stop after the page where this many sites were
    written, so a large rewrite can run in batches with a vacuum between them (a rerun skips written sites).
    """
    cfg = load_scoring()
    small_cfg = small_site_config(cfg)
    stats, last = RescoreStats(), ""
    while True:
        with session_scope() as session:
            rows = session.execute(
                text(
                    "SELECT site_id, kind, detail -> 'features', detail -> 'score', score, large_campus, "
                    "excluded, ST_AsBinary(ST_Centroid(geom)) FROM sites WHERE site_id > :last "
                    "ORDER BY site_id LIMIT :n"
                ),
                {"last": last, "n": PAGE},
            ).all()
            updates = []
            for site_id, kind, features, stored_score, score, large, excluded, centroid in rows:
                if kind == "small":
                    site_cfg = small_cfg
                else:
                    site_cfg = zoned_config(cfg, area_zone(cfg, centroid and wkb.loads(bytes(centroid))))
                new = rescored_row(features, site_cfg, stored_score)
                stats.add((score, large, excluded), new)
                # Unchanged rows are skipped: rewriting all 225k (3.4 GB with TOAST) could fill the disk.
                if needs_write(stored_score, new, (score, large, excluded)):
                    stats.written += 1
                    updates.append({"site_id": site_id} | new)
            if updates and not dry_run:
                session.execute(_FULL_UPDATE, updates)
        if not rows or (limit is not None and stats.written >= limit):
            break
        last = rows[-1][0]
    return stats


# --- Airport backfill: a fact with no points ---------------------------------------------------------------
#
# `dist_airport_km` and `airport_name` (owner request 16.12.2026, TAK question 1.26) score nothing, so the
# stored scores, verdicts and `site_history` stay as they are: only the two facts are merged into
# `detail.features`. A site whose stored facts already match is skipped, so a rerun writes nothing, and
# `limit` lets the first run go in batches with a vacuum between them (see `rescore_all`).

_FEATURES_MERGE = text(
    """
    UPDATE sites SET
        detail = jsonb_set(detail, '{features}', COALESCE(detail -> 'features', '{}'::jsonb)
                                                 || CAST(:facts AS jsonb))
    WHERE site_id = :site_id
    """
)


def airport_patch(stored_features: dict[str, Any] | None, geom: BaseGeometry, layer: Layer) -> dict[str, Any]:
    """The airport facts of one site as stored JSON, or {} when the stored ones are already these."""
    facts = to_jsonable(airport_facts(geom, layer))
    stored = stored_features or {}
    return {} if all(stored.get(k) == v for k, v in facts.items()) else facts


def backfill_airports(*, limit: int | None = None) -> tuple[int, int]:
    """Fill the nearest-airport facts on every stored site. Returns (sites seen, sites written).

    Raises when `connectivity.airports` is empty, so a missing list never wipes stored distances.
    """
    layer = airport_layer(load_scoring().connectivity)
    if layer is None:
        raise ValueError("connectivity.airports in config/scoring.yaml is empty")
    seen = written = 0
    last = ""
    while True:
        with session_scope() as session:
            rows = session.execute(
                text(
                    "SELECT site_id, detail -> 'features', ST_AsBinary(geom) "
                    "FROM sites WHERE site_id > :last ORDER BY site_id LIMIT :n"
                ),
                {"last": last, "n": PAGE},
            ).all()
            updates = []
            for site_id, features, geom in rows:
                facts = airport_patch(features, wkb.loads(bytes(geom)), layer)
                if facts:
                    updates.append({"site_id": site_id, "facts": json.dumps(facts, ensure_ascii=False)})
            if updates:
                session.execute(_FEATURES_MERGE, updates)
        seen, written = seen + len(rows), written + len(updates)
        if not rows or (limit is not None and written >= limit):
            break
        last = rows[-1][0]
    return seen, written
