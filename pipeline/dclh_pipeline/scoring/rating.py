"""Rating one stored site: which rules apply to it, its verdicts, and the `sites` columns they fill.

A search (`scoring/run.py`), a deepening (`deepen.py`), `rescore-all` (`rescore.py`) and `reprofile`
(`plan_refresh.py`) all rate sites. They share this module, so a new rule or column cannot reach one and
miss the others.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum
from typing import Any

from shapely.geometry.base import BaseGeometry
from sqlalchemy import text

from dclh_pipeline.config import (
    ProfilesConfig,
    Pse100,
    ScoringConfig,
    Target,
    load_profiles,
    load_scoring,
    load_sources,
)
from dclh_pipeline.model.planning import PlanRegister, gmina_plan_fact
from dclh_pipeline.profiles import ProfileVerdict, StationDistances, penalty_flags, profile_verdicts
from dclh_pipeline.scoring.types import Exclusion, SiteFeatures, SiteScore
from dclh_pipeline.scoring.zones import area_zone, zoned_config, zoned_profiles
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.ru import load_plan_register

# The exclusion the planner adds to sites of powiats outside the search area
# (`powiat_search.hide_sites_outside_aoi`). It is not a scoring rule, so a new score has to carry it over.
OUTSIDE_AOI_KEY = "outside_aoi"
# The exclusion of a site that is part of a site joined across a powiat border (`joined_sites.py`): same care.
JOINED_KEY = "in_joined_site"
NOT_STORED = ("score_low", "score_high", "caps")  # fields of `ProfileVerdict` left out of `sites.profiles`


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


def small_site_config(cfg: ScoringConfig) -> ScoringConfig:
    """The scoring config for small plots: their size range replaces the 10 ha minimum and ideal range.

    Their power comes from the grid, not from area × density, so the "below 60 MW" flag does not apply.
    """
    s = cfg.small
    target = Target(
        **{**cfg.target.model_dump(), "ha_min": s.ha_min, "ha_ideal": (s.ha_min, s.ha_max), "mw_min": 0}
    )
    return cfg.model_copy(update={"target": target})


@dataclass(frozen=True)
class SiteRules:
    """The scoring and profile rules one site is rated by (small plots and area zones have own minimums)."""

    scoring: ScoringConfig
    profiles: ProfilesConfig


@dataclass(frozen=True)
class RatingRules:
    """The configuration of one rating run, read once."""

    scoring: ScoringConfig
    small: ScoringConfig
    profiles: ProfilesConfig
    register: PlanRegister | None = None  # the latest act list; None: a site keeps the status its search saw

    @classmethod
    def load(cls) -> RatingRules:
        scoring = load_scoring()
        register = load_plan_register(SnapshotStore(get_settings().raw_dir), load_sources().get("ru_acts"))
        return cls(scoring, small_site_config(scoring), load_profiles(), register)

    def of(self, kind: str, geom: BaseGeometry | None) -> SiteRules:
        """The rules for a site; `geom` may be its centroid, which is all an area zone looks at."""
        if kind == "small":
            return SiteRules(self.small, self.profiles)
        zone = area_zone(self.scoring, geom)
        return SiteRules(zoned_config(self.scoring, zone), zoned_profiles(self.profiles, zone))

    def verdicts(
        self,
        features: SiteFeatures,
        exclusions: Sequence[Exclusion | dict[str, Any]],
        rules: SiteRules,
        *,
        parcel_id: str | None,
        node_km: float | None,
        node2_km: float | None,
    ) -> dict[str, ProfileVerdict]:
        """The verdicts of a stored site. The gmina's plan ogólny status comes from the latest act list and
        goes into the verdict only: the stored features keep what the search saw."""
        if self.register is not None:
            features = replace(features, gmina_plan_ogolny=gmina_plan_fact(parcel_id or "", self.register))
        return rate_profiles(
            features, exclusions, rules, stored_stations(self.scoring.pse100, node_km, node2_km)
        )


def stored_stations(rules: Pse100, node_km: float | None, node2_km: float | None) -> StationDistances:
    """The PSE station distances of `sites.node_km` / `node2_km` for the PSE 100+ profile."""
    return StationDistances(
        rules.max_km,
        node_km is not None,
        node_km,
        node2_km,
        rules.min_stations,
        rules.single_station_max_km,
    )


def with_outside_aoi(sc: SiteScore, stored_score: Mapping[str, Any] | None) -> SiteScore:
    """`sc` with the exclusions of the stored score that no scoring rule gives: outside the search area, or
    part of a joined site."""
    hidden = [
        Exclusion(e["key"], e["reason_pl"], e["mode"], e["penalty_points"])
        for e in (stored_score or {}).get("exclusions", [])
        if e["key"] in (OUTSIDE_AOI_KEY, JOINED_KEY)
    ]
    return replace(sc, excluded=True, exclusions=[*sc.exclusions, *hidden]) if hidden else sc


def rate_profiles(
    features: SiteFeatures,
    exclusions: Sequence[Exclusion | dict[str, Any]],
    rules: SiteRules,
    stations: StationDistances,
) -> dict[str, ProfileVerdict]:
    return profile_verdicts(features, rules.profiles, penalty_flags(exclusions), stations)


def score_columns(sc: SiteScore) -> dict[str, Any]:
    """The `sites` columns of a score; `score_json` goes to `detail.score`."""
    return {
        "score": sc.score,
        "upside_score": sc.upside_score,
        "completeness": sc.completeness,
        "excluded": sc.excluded,
        "grid_badge": sc.grid_badge.value,
        "large_campus": sc.large_campus,
        "split_suggested": sc.split_suggested,
        "flags": sc.flags_pl,
        "estimated_mw": sc.estimated_mw,
        "score_json": json.dumps(to_jsonable(sc), ensure_ascii=False),
    }


def verdict_columns(verdicts: Mapping[str, ProfileVerdict]) -> dict[str, Any]:
    """The `sites` columns of the profile verdicts.

    `NOT_STORED` follows from the stored features, so whoever needs it rates the site again (the QA reports).
    Stored, it would make the next `reprofile` rewrite every row.
    """
    stored = {
        name: {k: x for k, x in to_jsonable(v).items() if k not in NOT_STORED} for name, v in verdicts.items()
    }
    return {"profiles": json.dumps(stored, ensure_ascii=False)} | {
        f"verdict_{name}": v.category.value for name, v in verdicts.items()
    }


# `SET` fragments for the columns above. `detail` is left to the statement: each writer patches other keys.
SET_SCORE = """
    score = :score, upside_score = :upside_score, completeness = :completeness, excluded = :excluded,
    grid_badge = :grid_badge, large_campus = :large_campus, split_suggested = :split_suggested,
    flags = :flags, estimated_mw = COALESCE(:estimated_mw, estimated_mw)"""
SET_VERDICTS = """
    profiles = CAST(:profiles AS jsonb), verdict_built = :verdict_built,
    verdict_container = :verdict_container, verdict_pse100 = :verdict_pse100"""

UPDATE_VERDICTS = text(f"UPDATE sites SET {SET_VERDICTS} WHERE site_id = :site_id")
UPDATE_RATING = text(
    f"""
    UPDATE sites SET {SET_SCORE}, {SET_VERDICTS},
        detail = jsonb_set(detail, '{{score}}', CAST(:score_json AS jsonb))
    WHERE site_id = :site_id
    """
)
