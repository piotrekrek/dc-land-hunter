"""Fill one context fact (no points) on every stored site from its geometry, without a new search.

A search computes every fact, but the nightly run reaches each powiat only every few weeks. A fact that never
scores, such as the distance to a railway line (TAK 1.24), can be filled in from the stored geometry: only
`detail.features.<key>` changes; the score, profiles and `site_history` are left alone.

Rows whose stored fact already equals the new one are not written, so a rerun on the same snapshot writes
nothing. `limit` stops after about that many written sites, so a large rewrite can run in batches with a
`VACUUM` between them (each written row leaves a dead copy of its `detail` until then).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from shapely import wkb
from shapely.geometry.base import BaseGeometry
from sqlalchemy import text

from dclh_pipeline.db import session_scope
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.scoring.types import Fact, SiteFeatures

PAGE = 2000  # sites per page and transaction

_UPDATE = text(
    "UPDATE sites SET detail = jsonb_set(detail, CAST(:path AS text[]), CAST(:fact AS jsonb)) "
    "WHERE site_id = :site_id"
)


@dataclass
class BackfillStats:
    sites: int = 0
    written: int = 0
    missing: int = 0  # sites for which the fact came out missing (stored as JSON null)


def fact_json(fact: Fact[Any] | None) -> Any:
    """The stored JSON form of a fact (None stays null, like a search stores it)."""
    return to_jsonable(fact)


def backfill_fact(
    key: str,
    compute: Callable[[BaseGeometry], Fact[Any] | None],
    *,
    dry_run: bool = False,
    limit: int | None = None,
) -> BackfillStats:
    """Store `compute(geometry)` as `detail.features[key]` on every site whose stored one differs."""
    if key not in SiteFeatures.__dataclass_fields__:
        raise ValueError(f"unknown feature {key!r}")
    path = "{features," + key + "}"
    stats, last = BackfillStats(), ""
    while True:
        with session_scope() as session:
            rows = session.execute(
                text(
                    "SELECT site_id, detail -> 'features' -> :key, ST_AsBinary(geom) "
                    "FROM sites WHERE site_id > :last ORDER BY site_id LIMIT :n"
                ),
                {"key": key, "last": last, "n": PAGE},
            ).all()
            updates = []
            for site_id, stored, geom in rows:
                if geom is None:
                    continue
                new = fact_json(compute(wkb.loads(bytes(geom))))
                stats.sites += 1
                stats.missing += new is None
                if new != stored:
                    updates.append(
                        {"site_id": site_id, "path": path, "fact": json.dumps(new, ensure_ascii=False)}
                    )
            stats.written += len(updates)
            if updates and not dry_run:
                session.execute(_UPDATE, updates)
        if not rows or (limit is not None and stats.written >= limit):
            break
        last = rows[-1][0]
    return stats
