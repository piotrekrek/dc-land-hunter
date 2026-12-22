"""Confirmed "Teren zabudowany" reports: the site loses its points and leaves the lists and the map.

An admin confirms a site feedback report with the reason `built_up` (owner decision 22.12.2026; every other
reason stays a signal without effect). The site is then *held*: score 0, excluded, red in every profile, with
the reason on its card. Undoing the confirmation, or deleting the report, puts the old values back.

What is held is derived from the confirmed reports, so it outlives the nightly search, which rewrites `sites`:
- `write_sites` holds a fresh site that matches a confirmed report (`Report.covers`);
- the writers that update stored rows (deepen, rescore, reprofile) keep the hold they find;
- `sync` brings all stored sites in line. The API calls it after a decision, the planner every night.

`hold_*` and `release_*` are exact inverses on the stored JSON. The score taken away is the (negative) points
of the penalty item, so nothing else has to be stored.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.scoring import history
from dclh_pipeline.scoring.rating import SET_VERDICTS

KEY = "confirmed_built_up"
SOURCE_ID = "site_feedback"
REASON_PL = "teren zabudowany (zgłoszenie zatwierdzone przez administratora)"
MIN_SHARE = 0.5  # a report covers a re-cut site when its land makes up at least this much of it
_CATEGORY_BEFORE = "category_before_hold"


# --- the stored JSON --------------------


def held_at(score: Mapping[str, Any] | None) -> str | None:
    """When the report behind the hold was confirmed (ISO), or None when this stored score is not held."""
    item = next((i for i in (score or {}).get("items", []) if i["key"] == KEY), None)
    return None if item is None else str(item["as_of"])


def hold_score(score: dict[str, Any], at: str) -> dict[str, Any]:
    """The stored score with all its points taken away and the site excluded. No change when already held."""
    if held_at(score) is not None:
        return score
    penalty = {
        "key": KEY,
        "category": "penalty",
        "label_pl": "Potwierdzony teren zabudowany",
        "points": -score["score"],
        "max_points": 0.0,
        "upside_points": -score["upside_score"],
        "confidence": "verified",
        "source_id": SOURCE_ID,
        "as_of": at,
        "explanation_pl": "Zgłoszenie zatwierdzone: istniejąca zabudowa wyklucza budowę.",
        "value": True,
    }
    exclusion = {"key": KEY, "reason_pl": REASON_PL, "mode": "exclude", "penalty_points": 0.0}
    return score | {
        "score": 0.0,
        "upside_score": 0.0,
        "excluded": True,
        "items": [*score["items"], penalty],
        "exclusions": [*score["exclusions"], exclusion],
    }


def release_score(score: dict[str, Any]) -> dict[str, Any]:
    """The stored score as it was before `hold_score`. No change when it is not held."""
    item = next((i for i in score["items"] if i["key"] == KEY), None)
    if item is None:
        return score
    exclusions = [e for e in score["exclusions"] if e["key"] != KEY]
    return score | {
        "score": abs(item["points"]),
        "upside_score": abs(item["upside_points"]),
        "excluded": any(e["mode"] == "exclude" for e in exclusions),
        "items": [i for i in score["items"] if i["key"] != KEY],
        "exclusions": exclusions,
    }


def hold_profiles(profiles: dict[str, Any], at: str) -> dict[str, Any]:
    """Every stored profile verdict turned red, with the report as its first blocker."""
    blocker = {"key": KEY, "text_pl": REASON_PL, "source_id": SOURCE_ID, "as_of": at}
    return {
        name: v
        if _CATEGORY_BEFORE in v
        else v | {"category": "red", "blockers": [blocker, *v["blockers"]], _CATEGORY_BEFORE: v["category"]}
        for name, v in profiles.items()
    }


def release_profiles(profiles: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for name, v in profiles.items():
        if _CATEGORY_BEFORE in v:
            v = {k: x for k, x in v.items() if k != _CATEGORY_BEFORE} | {
                "category": v[_CATEGORY_BEFORE],
                "blockers": [b for b in v["blockers"] if b["key"] != KEY],
            }
        out[name] = v
    return out


def hold_columns(columns: dict[str, Any], at: str | None) -> dict[str, Any]:
    """The `sites` columns of `scoring/rating.py` (score, verdicts or both) held since `at`, or as they are."""
    if at is None:
        return columns
    out = dict(columns)
    if "score_json" in out:
        out |= _score_columns(hold_score(json.loads(out["score_json"]), at))
    if "profiles" in out:
        out |= _verdict_columns(hold_profiles(json.loads(out["profiles"]), at))
    return out


def _score_columns(score: dict[str, Any]) -> dict[str, Any]:
    return {k: score[k] for k in ("score", "upside_score", "excluded")} | {
        "score_json": json.dumps(score, ensure_ascii=False)
    }


def _verdict_columns(profiles: dict[str, Any]) -> dict[str, Any]:
    return {"profiles": json.dumps(profiles, ensure_ascii=False)} | {
        f"verdict_{name}": v["category"] for name, v in profiles.items()
    }


# --- which sites a report covers --------------------


@dataclass(frozen=True)
class Report:
    """A confirmed `built_up` report with the land it was about, from its snapshot."""

    site_id: str
    parcels: frozenset[str]
    area_ha: float
    confirmed_at: str

    def covers(self, parcel_ids: Collection[str], area_ha: float) -> bool:
        """Is this site the reported land? `site_id` hashes the parcel set, so a re-cut site has a new id.

        Yes when at least half of its parcels were reported, or when it holds all the reported parcels and
        they are at least half of its area. A larger site with one small built-up parcel stays.
        """
        shared = len(self.parcels.intersection(parcel_ids))
        if not shared:
            return False
        if shared >= MIN_SHARE * len(set(parcel_ids)):
            return True
        return shared == len(self.parcels) and self.area_ha >= MIN_SHARE * area_ha


_REPORTS = text(
    """
    SELECT site_id, snapshot, resolved_at FROM site_feedback
    WHERE status = 'confirmed' AND reason = 'built_up'
      AND (CAST(:powiat AS text) IS NULL OR snapshot ->> 'teryt' = :powiat)
    ORDER BY resolved_at, id
    """
)


def confirmed_reports(session: Session, powiat: str | None = None) -> list[Report]:
    return [
        Report(
            r.site_id,
            frozenset(r.snapshot["parcel_ids"]),
            float(r.snapshot["area_ha"]),
            (r.resolved_at or datetime.now(UTC)).isoformat(),
        )
        for r in session.execute(_REPORTS, {"powiat": powiat})
    ]


def confirmed_at(reports: Sequence[Report], parcel_ids: Collection[str], area_ha: float) -> str | None:
    """When the first report covering this site was confirmed; None when no report covers it."""
    return next((r.confirmed_at for r in reports if r.covers(parcel_ids, area_ha)), None)


# --- stored sites --------------------

_CANDIDATES = text(
    """
    SELECT site_id FROM sites WHERE built_up_confirmed
    UNION
    SELECT site_id FROM sites
    WHERE powiat IN (SELECT snapshot ->> 'teryt' FROM site_feedback
                     WHERE status = 'confirmed' AND reason = 'built_up')
      AND parcel_ids && CAST(:parcels AS text[])
    """
)
_LOCK = """
    SELECT site_id, powiat, kind, parcel_ids, area_ha, estimated_mw, detail -> 'score' AS score, profiles
    FROM sites WHERE site_id = ANY(:ids) ORDER BY site_id FOR UPDATE
"""
_UPDATE = text(
    f"""
    UPDATE sites SET {SET_VERDICTS},
        built_up_confirmed = :held, score = :score, upside_score = :upside_score, excluded = :excluded,
        detail = jsonb_set(detail, '{{score}}', CAST(:score_json AS jsonb))
    WHERE site_id = :site_id
    """
)


def sync(session: Session, *, skip_locked: bool = False) -> int:
    """Hold every stored site a confirmed report covers and release the others. Returns how many changed.

    Runs inside the caller's transaction and is idempotent. The change goes to `site_history` like one a
    search makes (dropped, or new again). `skip_locked`: leave rows another transaction holds for next time.
    """
    reports = confirmed_reports(session)
    parcels = sorted({p for r in reports for p in r.parcels})
    ids = list(session.scalars(_CANDIDATES, {"parcels": parcels}))
    if not ids:
        return 0
    now = datetime.now(UTC)
    updates = []
    lock = text(_LOCK + (" SKIP LOCKED" if skip_locked else ""))
    for r in session.execute(lock, {"ids": ids}):
        at = confirmed_at(reports, r.parcel_ids, r.area_ha)
        if (at is not None) == (held_at(r.score) is not None):
            continue
        profiles = r.profiles or {}
        if at is not None:
            score, profiles = hold_score(r.score, at), hold_profiles(profiles, at)
        else:
            score, profiles = release_score(r.score), release_profiles(profiles)
        updates.append(
            {
                "site_id": r.site_id,
                "powiat": r.powiat,
                "kind": r.kind,
                "area_ha": r.area_ha,
                "estimated_mw": r.estimated_mw,
                "held": at is not None,
                **dict.fromkeys(history.VERDICTS),  # a profile the stored site does not have yet
                **_score_columns(score),
                **_verdict_columns(profiles),
            }
        )
    if updates:
        history.record_changes(session, [u for u in updates if u["powiat"]], scored_at=now)
        session.execute(_UPDATE, updates)
    return len(updates)
