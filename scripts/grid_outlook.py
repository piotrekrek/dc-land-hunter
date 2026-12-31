"""Offline screening for future load projects. See docs/GRID_OUTLOOK.md."""

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from shapely import Point, box, from_wkt

from dclh_pipeline.config import load_scoring
from dclh_pipeline.sources.prg import POLAND_BOUNDS

BOUNDS = box(*POLAND_BOUNDS)
STAGES = ("building", "contracted", "permitted", "planned")
Label = Annotated[str, Field(min_length=1, max_length=160)]


class Input(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Site(Input):
    site_id: Label
    wkt: str = Field(min_length=1)


class Revision(Input):
    project_id: Label
    source_id: Label
    as_of: date
    confidence: Literal["verified", "estimated", "missing"]
    status: Literal[
        "building", "contracted", "permitted", "planned", "delayed", "cancelled", "operating", "unknown"
    ]
    purpose: Literal["load", "generation", "storage", "unknown"]
    kind: Literal["gpz", "pse"]
    target_year: int | None = None
    xy: tuple[float, float] | None = None
    uncertainty_m: float | None = Field(default=None, ge=0)


class Snapshot(Input):
    crs: Literal["EPSG:2180"]
    source_id: Label
    as_of: date
    confidence: Literal["verified", "estimated", "missing"]
    sites: list[Site] = Field(min_length=1, max_length=5000)
    revisions: list[Revision] = Field(min_length=1, max_length=1000)


def review_reason(r: Revision, cutoff: date) -> str | None:
    if r.status not in STAGES:
        return r.status
    if r.purpose != "load":
        return "load_unconfirmed"
    if r.confidence == "missing":
        return "missing_evidence"
    if (cutoff - r.as_of).days > 365:
        return "stale"
    if r.target_year is None:
        return "undated_target"
    if r.target_year < cutoff.year:
        return "past_target"
    if r.target_year > cutoff.year + 10:
        return "beyond_horizon"
    if r.xy is None or r.uncertainty_m is None or not BOUNDS.covers(Point(r.xy)):
        return "unresolved_location"
    return None


def rank(snapshot: Snapshot, cutoff: date) -> dict:
    if not 0 <= (cutoff - snapshot.as_of).days <= 365 or snapshot.confidence == "missing":
        raise ValueError("A recent site snapshot known by the cutoff is required")
    if len({s.site_id for s in snapshot.sites}) != len(snapshot.sites):
        raise ValueError("Duplicate site ID")
    # Resolve revisions before filtering, so cancellations and missing updates supersede old plans.
    latest = {}
    changes = []
    seen = set()
    for r in sorted(snapshot.revisions, key=lambda r: r.as_of):
        if r.as_of > cutoff:
            continue
        key = (r.project_id, r.as_of)
        if key in seen:
            raise ValueError("Reconcile duplicate project/date before screening")
        seen.add(key)
        prior = latest.get(r.project_id)
        if prior is not None:
            fields = ("status", "target_year", "purpose", "kind", "confidence", "uncertainty_m")
            delta = {
                name: [getattr(prior, name), getattr(r, name)]
                for name in fields
                if getattr(prior, name) != getattr(r, name)
            }
            if delta or prior.xy != r.xy:
                changes.append(
                    dict(
                        project_id=r.project_id,
                        source_id=r.source_id,
                        previous_source_id=prior.source_id,
                        as_of=r.as_of.isoformat(),
                        previous_as_of=prior.as_of.isoformat(),
                        confidence=r.confidence,
                        changes=delta,
                        location_changed=prior.xy != r.xy,
                    )
                )
        latest[r.project_id] = r

    cfg = load_scoring()
    limits = {"gpz": cfg.prefilter.gpz110_km * 1000, "pse": cfg.prefilter.node_220_400_km * 1000}
    projects = []
    signals = []
    for key in sorted(latest):
        r = latest[key]
        reason = review_reason(r, cutoff)
        meta = r.model_dump(mode="json", exclude={"xy"})
        projects.append({**meta, "review_reason": reason})
        if reason is None:
            years = r.target_year - cutoff.year
            horizon = 2 if years <= 2 else 5 if years <= 5 else 10
            signals.append((r, Point(r.xy), horizon))
    rows = []
    for s in snapshot.sites:
        geom = from_wkt(s.wkt)
        if (
            geom.geom_type not in {"Polygon", "MultiPolygon"}
            or geom.is_empty
            or not geom.is_valid
            or not BOUNDS.covers(geom)
        ):
            raise ValueError("Expected a valid EPSG:2180 site polygon inside Poland bounds")
        eligible = []
        borderline = []
        for r, point, horizon in signals:
            distance = geom.distance(point)
            limit = limits[r.kind]
            if distance - r.uncertainty_m > limit:
                continue
            if distance + r.uncertainty_m > limit:
                borderline.append(r.project_id)
                continue
            order = (
                horizon,
                r.confidence != "verified",
                STAGES.index(r.status),
                r.target_year,
                distance + r.uncertainty_m,
                -r.as_of.toordinal(),
                r.project_id,
            )
            eligible.append(
                (
                    order,
                    {
                        "project_id": r.project_id,
                        "source_id": r.source_id,
                        "as_of": min(snapshot.as_of, r.as_of).isoformat(),
                        "confidence": "estimated",
                        "horizon_years": horizon,
                        "target_year": r.target_year,
                        "status": r.status,
                        "distance_m": round(distance, 1),
                        "upper_distance_m": round(distance + r.uncertainty_m, 1),
                    },
                )
            )
        eligible.sort()
        rows.append(
            (
                eligible[0][0] if eligible else (99,),
                s.site_id,
                {
                    "site_id": s.site_id,
                    "best": eligible[0][1] if eligible else None,
                    "alternatives": [m["project_id"] for _, m in eligible[1:]],
                    "check_location": borderline,
                },
            )
        )
    return {
        "notice": "Research priority only. No connection capacity or commissioning date is confirmed.",
        "cutoff": cutoff.isoformat(),
        "site_snapshot": snapshot.model_dump(mode="json", exclude={"sites", "revisions"}),
        "radius_m": limits,
        "projects": projects,
        "changes": sorted(changes, key=lambda x: (x["as_of"], x["project_id"])),
        "ranked": [row for _, _, row in sorted(rows) if row["best"]],
        "unranked": [row for _, _, row in sorted(rows) if not row["best"]],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--as-of", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    print(
        json.dumps(
            rank(Snapshot.model_validate_json(args.snapshot.read_bytes()), args.as_of),
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        )
    )
